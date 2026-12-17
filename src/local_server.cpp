// Bundled private server: the official backend of the 4.2.5 client is gone, so the launcher starts
// server/server.py (Python, standard library only) next to the exe and points the game at it.
//   - skipped when gamedata/hosts.txt exists (the user chose another server) or OAC_NO_SERVER is set
//   - Windows: server\python\python.exe (embeddable Python shipped in the package), else py / python
//   - the server dies with the launcher (PR_SET_PDEATHSIG on Linux, a kill-on-close job on Windows)
#include "local_server.h"
#include "hle.h"
#include <filesystem>
#include <string>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#else
#include <csignal>
#include <fcntl.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace fs = std::filesystem;
extern std::string g_default_hosts;

// what the game must be told when it talks to the bundled server (same as server/hosts.txt.example)
static const char* kLocalHosts =
    "*.gameloft.com 127.0.0.1\n"
    "gameloft.com 127.0.0.1\n"
    "port 80 8080\n"
    "port 443 8443\n";

static std::string find_server(const std::string& exe_dir) {
    std::error_code ec;
    // packaged layout: <exe dir>/server; development build: build/<target>/ -> repository root
    for (const char* rel : {"server", "../../server", "../server"}) {
        fs::path p = fs::u8path(exe_dir) / rel / "server.py";
        if (fs::exists(p, ec)) { auto u = fs::weakly_canonical(p.parent_path(), ec).u8string(); return std::string(u.begin(), u.end()); }
    }
    return {};
}

#ifdef _WIN32
static HANDLE g_job = nullptr, g_proc = nullptr;

static bool spawn(const std::wstring& cmd, const std::wstring& cwd) {
    STARTUPINFOW si{}; si.cb = sizeof si;
    PROCESS_INFORMATION pi{};
    std::wstring c = cmd;
    if (!CreateProcessW(nullptr, c.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW | CREATE_SUSPENDED, nullptr, cwd.c_str(), &si, &pi))
        return false;
    if (!g_job) {
        g_job = CreateJobObjectW(nullptr, nullptr);
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION li{};
        li.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(g_job, JobObjectExtendedLimitInformation, &li, sizeof li);
    }
    AssignProcessToJobObject(g_job, pi.hProcess);
    ResumeThread(pi.hThread); CloseHandle(pi.hThread);
    // a missing interpreter (e.g. the Store "python" stub) exits at once: try the next one
    if (WaitForSingleObject(pi.hProcess, 700) == WAIT_OBJECT_0) {
        DWORD code = 0; GetExitCodeProcess(pi.hProcess, &code); CloseHandle(pi.hProcess);
        logf("local server: %ls exited at once (code %lu)", cmd.c_str(), (unsigned long)code);
        return false;
    }
    g_proc = pi.hProcess;
    return true;
}

bool local_server_start(const std::string& exe_dir, const std::string& root) {
    std::error_code ec;
    if (getenv("OAC_NO_SERVER") || fs::exists(fs::u8path(root + "/hosts.txt"), ec)) return false;
    std::string dir = find_server(exe_dir);
    if (dir.empty()) { logf("local server: no server/ folder next to the exe"); return false; }
    std::wstring wdir = fs::u8path(dir).wstring();
    std::wstring script = L"\"" + wdir + L"\\server.py\"";
    std::vector<std::wstring> cmds;
    fs::path embedded = fs::u8path(dir) / "python" / "python.exe";
    if (fs::exists(embedded, ec)) cmds.push_back(L"\"" + embedded.wstring() + L"\" -E -s " + script);
    cmds.push_back(L"py -3 -E -s " + script);
    cmds.push_back(L"python -E -s " + script);
    for (auto& c : cmds)
        if (spawn(c, wdir)) {
            logf("local server started: %ls", c.c_str());
            g_default_hosts = kLocalHosts;
            return true;
        }
    logf("local server: could not start Python (put the embeddable Python in %s\\python)", dir.c_str());
    return false;
}

void local_server_stop() {
    if (g_proc) { TerminateProcess(g_proc, 0); CloseHandle(g_proc); g_proc = nullptr; }
}
#else
static pid_t g_pid = 0;

bool local_server_start(const std::string& exe_dir, const std::string& root) {
    std::error_code ec;
    if (getenv("OAC_NO_SERVER") || fs::exists(fs::u8path(root + "/hosts.txt"), ec)) return false;
    std::string dir = find_server(exe_dir);
    if (dir.empty()) { logf("local server: no server/ folder next to the exe"); return false; }
    std::string script = dir + "/server.py";
    pid_t parent = getpid();
    pid_t pid = fork();
    if (pid < 0) { logf("local server: fork failed"); return false; }
    if (pid == 0) {
        prctl(PR_SET_PDEATHSIG, SIGTERM);
        if (getppid() != parent) _exit(0);
        int nul = open("/dev/null", O_RDWR);
        if (nul >= 0) { dup2(nul, 0); dup2(nul, 1); dup2(nul, 2); }
        if (chdir(dir.c_str()) != 0) _exit(127);
        execlp("python3", "python3", "-E", "-s", script.c_str(), (char*)nullptr);
        _exit(127);
    }
    usleep(300 * 1000);
    int st = 0;
    if (waitpid(pid, &st, WNOHANG) == pid) { logf("local server: python3 not found or the server failed (status %d)", st); return false; }
    g_pid = pid;
    g_default_hosts = kLocalHosts;
    logf("local server started: python3 %s (pid %d)", script.c_str(), (int)pid);
    return true;
}

void local_server_stop() {
    if (g_pid > 0) { kill(g_pid, SIGTERM); waitpid(g_pid, nullptr, 0); g_pid = 0; }
}
#endif
