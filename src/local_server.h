#pragma once
#include <string>
// Starts the bundled private server (server/server.py) unless gamedata/hosts.txt exists or
// OAC_NO_SERVER is set; on success the game's Gameloft hosts are redirected to it.
bool local_server_start(const std::string& exe_dir, const std::string& root);
void local_server_stop();
