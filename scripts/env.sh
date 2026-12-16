# Shared settings for the build scripts (sourced, not executed; the caller sets ROOT).
# ROOT = repository root, DEPS = downloaded toolchain/libraries (not in git).
DEPS=${OAC_DEPS:-$ROOT/deps}
export PATH="$DEPS/bin:$PATH"
