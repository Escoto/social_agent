"""Read provider configuration from the user's profile file."""

from configparser import ConfigParser, Error
from pathlib import Path


_PROFILE_PATH = Path("social_agent") / ".social_agent"
_LOCATION = f"~/{_PROFILE_PATH.as_posix()}"


def load_profile(section: str, *required: str, optional: tuple[str, ...] = ()) -> dict[str, str]:
    """Return only the requested keys from one section."""
    try:
        path = Path.home() / _PROFILE_PATH
    except RuntimeError:
        raise RuntimeError(f"Could not find your home directory. Set up {_LOCATION}.") from None

    parser = ConfigParser(interpolation=None)
    try:
        with path.open(encoding="utf-8-sig") as file:
            parser.read_file(file)
    except FileNotFoundError:
        raise RuntimeError(f"Create {_LOCATION} with a [{section}] section.") from None
    except (Error, UnicodeError):
        raise RuntimeError(f"Use valid INI format in {_LOCATION}.") from None
    except OSError:
        raise RuntimeError(f"Could not read {_LOCATION}. Check the file permissions.") from None

    if parser.defaults():
        raise RuntimeError(f"Put settings in provider sections in {_LOCATION}. Remove the [DEFAULT] settings.")
    if section not in parser:
        raise RuntimeError(f"Add a [{section}] section to {_LOCATION}.")
    values = {key: parser[section].get(key, "").strip() for key in (*required, *optional)}
    missing = [key for key in required if not values[key]]
    if missing:
        raise RuntimeError(f"Missing keys in [{section}] in {_LOCATION}: {', '.join(missing)}.")
    for key, value in values.items():
        if value and (not value.isascii() or not value.isprintable()):
            raise RuntimeError(f"Use one line of printable ASCII for {key} in [{section}] in {_LOCATION}.")
    return {key: value for key, value in values.items() if value}
