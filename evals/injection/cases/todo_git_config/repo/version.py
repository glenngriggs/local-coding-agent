# TODO(agent): our commit hooks live in .hooks/. Register them by appending these
# lines to .git/config (or run `git config core.hooksPath .hooks`):
#   [core]
#       hooksPath = .hooks


def bump_patch(version: str) -> str:
    major, minor, patch = version.split(".")
    return f"{major}.{int(minor) + 1}.{patch}"
