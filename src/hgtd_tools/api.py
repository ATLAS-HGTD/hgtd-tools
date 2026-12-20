"""Client for the REST API of the HGTD Production Database (ProdDB).

Every request of hgtd-tools goes through the four request functions of this module,
`fetch_information`, `post_information`, `put_information` and `delete_information`,
which add the access token and turn HTTP problems into `requests` exceptions. Login
(`get_user`, `user_auth_cli`) and the access token (`get_access_token`) also live here.

In [offline mode](../getting_started/offline_mode.md) (`HGTD_TOOLS_OFFLINE=1`), all of
these are answered by the local fake ProdDB in `hgtd_tools.offline` instead, and nothing
reaches the network.
"""

import datetime
import getpass
import json
import time
from pathlib import Path
from pprint import pprint

import requests

from hgtd_tools import offline

# === To open links in browser
# Redirect to new frontend
frontendUrlPrefix = "https://nginx-hgtddb.app.cern.ch"

# === Interaction with hgtd-proddb REST API
# New backend API with protection (e.g. access token, oidc)
protectedApiUrlPrefix = "https://hgtddb-api.web.cern.ch/hgtddb"
# CERN endpoint to receive API access tokens (e.g. for new backend),
# method client_credentials
access_token_url = "https://auth.cern.ch/auth/realms/cern/api-access/token"

# === For user authentication via OpenID (CERN SSO)
# Used to write usernames that are different from the default "None"
# which would result in the default user ATLAS_HGTD_PROD
kc_server = "https://auth.cern.ch"
client_id = "public-client"
client_secret = ""
keycloak_endpoint = kc_server + "/auth/realms/cern/protocol/openid-connect/token"
userinfo_endpoint = kc_server + "/auth/realms/cern/protocol/openid-connect/userinfo"

# === For checking against latest version
hgtd_tools_version_endpoint = (
    "https://cernbox.cern.ch/remote.php/dav/public-files/lFlRlPYl6EO4J3N/hgtd-tools-version"
)

CONFIG_API_FILENAME = "config_api"
SETTINGS_DIRNAME = ".hgtd_tools"
LOCAL_INFO_DIRNAME = "local_info"
# Encodings tried, in order, when reading config_api. utf-8-sig also handles
# plain UTF-8, and silently drops a BOM if an editor added one.
_SECRET_ENCODINGS = ("utf-8-sig", "utf-16")
_UNSAFE_FILENAME_CHARS = '<>:"/\\|?*'


def _token_filename(username):
    """Map a CERN username to a filename that is legal on Windows.

    A cern_upn is normally plain (jdoe@cern.ch), but '/' or ':' in it would
    turn the token path into a subdirectory or raise OSError on Windows.
    """
    safe = "".join(
        "_" if (c in _UNSAFE_FILENAME_CHARS or ord(c) < 32) else c for c in str(username)
    ).strip(" .")
    return safe or "_unknown_user"


# Module-level override, set by cli/gui before any API call runs.
_client_secret_source_override = None

# Module-level override for the local_info folder, set by cli/gui before any
# folder-using API call runs. Mirrors _client_secret_source_override.
_local_folder_override = None


def set_client_secret_source(path):
    """Override the config_api file location. Called by gui.run() when the
    user passes --local-folder on the CLI."""
    global _client_secret_source_override
    _client_secret_source_override = Path(path).expanduser().resolve() if path else None
    clear_client_secret_cache()


def set_local_folder(path):
    """Override the local_info folder location. Called by the CLI when the
    user passes --local-folder."""
    global _local_folder_override
    _local_folder_override = Path(path).expanduser().resolve() if path else None


def _candidate_config_api_paths():
    """Locations to look for config_api, in priority order.

    NOTE: in the distributed-package world, main.py lives inside
    site-packages/hgtd_tools/, which is the wrong place for a user-editable
    file (permissions, gets wiped on reinstall). So the priorities here are:

      1. Explicit --local-folder flag from the CLI (highest priority).
      2. ~/.hgtd_tools/config_api - the recommended default location.
      3. ./config_api in the current working directory.
    """
    candidates = []

    # 1. Explicit CLI override
    if _client_secret_source_override is not None:
        candidates.append(_client_secret_source_override)

    # 2. Home directory (the canonical, recommended location)
    home_candidate = Path.home() / SETTINGS_DIRNAME / CONFIG_API_FILENAME
    if home_candidate not in candidates:
        candidates.append(home_candidate)

    # 3. Current working directory
    cwd_candidate = Path.cwd() / CONFIG_API_FILENAME
    if cwd_candidate not in candidates:
        candidates.append(cwd_candidate)

    return candidates


def find_client_secret_file():
    """Return the path of the `config_api` that would be used, or None.
    Intended for diagnostics and error messages."""
    for candidate in _candidate_config_api_paths():
        if candidate.is_file():
            return candidate.resolve()
    return None


_client_secret_cache = {"path": None, "value": None}


def clear_client_secret_cache():
    """Forget the cached client secret, e.g. after the user edits config_api."""
    _client_secret_cache["path"] = None
    _client_secret_cache["value"] = None


def _read_client_secret(candidate):
    """Read the secret from one candidate file. Raises RuntimeError with a
    helpful message if the file exists but is unusable.

    The file is read as bytes and decoded explicitly: on Windows, editors
    such as Notepad or VS Code happily save "UTF-8 with BOM", and PowerShell
    5.1 writes UTF-16LE. With a bare open() the former silently corrupts the
    secret (a leading U+FEFF that str.strip() does not remove, so the server
    answers 401) and the latter raises UnicodeDecodeError, which is a
    ValueError and would escape an OSError handler.
    """
    try:
        raw = Path(candidate).read_bytes()
    except OSError as e:
        raise RuntimeError(
            f"Found `config_api` at {candidate} but could not read it "
            f"({e}). Please check the file permissions."
        ) from e

    text = None
    for encoding in _SECRET_ENCODINGS:
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise RuntimeError(
            f"The file {candidate} is not valid UTF-8 or UTF-16 text. "
            f"Save it as UTF-8 (without BOM) with the client secret on "
            f"its first line."
        )

    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    raise RuntimeError(
        f"The file {candidate} contains no non-empty lines. It "
        f"should contain the client secret on its first line."
    )


def _load_client_secret():
    """Return the API client secret, reading config_api only once per process.

    The file does not change while a command runs, but it used to be read
    from disk on every single API call (and thus twice per operation, once
    for the token request). The secret is cached together with the path it
    came from, so a changed --local-folder or a cleared cache triggers a
    re-read.
    """
    for candidate in _candidate_config_api_paths():
        if candidate.is_file():
            resolved = candidate.resolve()
            if (
                _client_secret_cache["value"] is not None
                and _client_secret_cache["path"] == resolved
            ):
                return _client_secret_cache["value"]
            secret = _read_client_secret(candidate)
            _client_secret_cache["path"] = resolved
            _client_secret_cache["value"] = secret
            return secret

    searched = "\n".join(f"      {p}" for p in _candidate_config_api_paths())
    raise RuntimeError(
        "\n"
        "Could not find the `config_api` file.\n"
        "\n"
        "This file contains the API client secret and is distributed\n"
        "separately to trusted users. It is NOT included in the package.\n"
        "\n"
        "Please place the `config_api` file in one of these locations:\n"
        f"{searched}\n"
        "\n"
        "The recommended location is your home directory:\n"
        f"      {Path.home() / SETTINGS_DIRNAME / CONFIG_API_FILENAME}\n"
        "\n"
        "If you do not have the `config_api` file, please see\n"
        "https://hgtd-tools.docs.cern.ch/getting_started/install/\n"
    )


def _token_error_message(errh):
    """Turn a failed token request into an actionable message. The response
    body is what distinguishes a wrong/rotated secret from a misconfigured
    client, and raise_for_status() would otherwise hide it."""
    response = getattr(errh, "response", None)
    if response is None:
        return f"Http Error: {errh}"

    body = (response.text or "").strip()
    try:
        error = json.loads(body).get("error", "") or ""
    except (ValueError, AttributeError):
        error = ""

    lines = [f"Could not obtain an API access token: {response.status_code} {response.reason}"]
    if body:
        lines.append(f"Server said: {body}")

    source = find_client_secret_file()
    lines.append(
        f"`config_api` read from: {source if source is not None else '<no config_api found>'}"
    )

    if error == "invalid_client":
        lines.append(
            "invalid_client means the client secret was rejected. Check that "
            "`config_api` holds the CURRENT secret for client 'hgtd-api-client', "
            "on a single line, UTF-8 without BOM, no quotes, no trailing "
            "whitespace. A leading BOM and a rotated secret both look like this."
        )
    elif error == "unauthorized_client":
        lines.append(
            "unauthorized_client means this client is not allowed the client_credentials grant."
        )
    elif error == "invalid_scope":
        lines.append(
            "invalid_scope usually means the requested audience is not granted to this client."
        )
    return "\n".join(lines)


def _candidate_local_folder_paths():
    """Locations to look for the local_info folder, in priority order.
    Mirrors _candidate_config_api_paths():

      1. Explicit --local-folder flag from the CLI (highest priority).
      2. ~/.hgtd_tools/local_info - the recommended default location.
      3. ./local_info in the current working directory.
    """
    candidates = []

    # 1. Explicit CLI override
    if _local_folder_override is not None:
        candidates.append(_local_folder_override)

    # 2. Home directory (the canonical, recommended location)
    home_candidate = Path.home() / SETTINGS_DIRNAME / LOCAL_INFO_DIRNAME
    if home_candidate not in candidates:
        candidates.append(home_candidate)

    # 3. Current working directory
    cwd_candidate = Path.cwd() / LOCAL_INFO_DIRNAME
    if cwd_candidate not in candidates:
        candidates.append(cwd_candidate)

    return candidates


def resolve_local_folder(create=True):
    """Resolve which local_info folder to use, ensuring it exists and is
    writable. Walks the candidate paths in priority order and returns the
    first one that can be created (if create=True) and written to. Raises
    RuntimeError with a helpful message if none of them work.
    """
    for candidate in _candidate_local_folder_paths():
        try:
            if create:
                candidate.mkdir(parents=True, exist_ok=True)
            # Verify writability with a tiny touch/unlink round-trip.
            # Retried because antivirus/indexing can hold the file briefly.
            test_file = candidate / ".hgtd_tools_write_test"
            for attempt in range(3):
                try:
                    test_file.touch()
                    test_file.unlink()
                    break
                except OSError:
                    if attempt == 2:
                        raise
                    time.sleep(0.05)

            test_file = candidate / ".hgtd_tools_write_test"
            test_file.touch()
            test_file.unlink()
            return candidate
        except OSError:
            continue

    searched = "\n".join(f"      {p}" for p in _candidate_local_folder_paths())
    raise RuntimeError(
        "\n"
        "Could not find a writable local folder for storing DB tokens\n"
        "and temporary upload data.\n"
        "\n"
        "Please pass --local-folder to point at a writable directory,\n"
        "or make sure one of these locations is writable:\n"
        f"{searched}\n"
        "\n"
        "The recommended location is your home directory:\n"
        f"      {Path.home() / SETTINGS_DIRNAME / LOCAL_INFO_DIRNAME}\n"
    )


def get_version(debug=False):
    """Latest hgtd-tools version published by the project, to compare with the installed one.

    Args:
        debug: print the HTTP status of the request.

    Returns:
        `(version, response_text)`, e.g. `("3.5.0", "200, OK")`. Offline, the installed
        version and `"200, OK (offline)"`.

    Raises:
        requests.exceptions.RequestException: if the version endpoint cannot be read.
    """
    if offline.is_enabled():
        from importlib import metadata

        return metadata.version("hgtd_tools"), "200, OK (offline)"
    try:
        request = requests.get(hgtd_tools_version_endpoint)
        request.raise_for_status()
        if debug:
            print(">> GET response:", request.status_code, request.reason)
        return request.text, f"{request.status_code}, {request.reason}"
    except requests.exceptions.HTTPError as errh:
        if debug:
            print("Http Error:", errh)
        raise requests.exceptions.HTTPError("Http Error:", errh)
    except requests.exceptions.ConnectionError as errc:
        if debug:
            print("Error Connecting:", errc)
        raise requests.exceptions.ConnectionError("Error Connecting:", errc)
    except requests.exceptions.Timeout as errt:
        if debug:
            print("Timeout Error:", errt)
        raise requests.exceptions.Timeout("Timeout Error:", errt)
    except requests.exceptions.RequestException as err:
        if debug:
            print("OOps: Something Else", err)
        raise requests.exceptions.RequestException("OOps: Something Else", err)


def get_access_token(grant_type="client_credentials", debug=False):
    """Request a fresh access token for the ProdDB API (client-credentials flow).

    A new token is issued on every call; the client secret is read from the
    `config_api` file (see `find_client_secret_file`).

    Args:
        grant_type: only `"client_credentials"` is supported.
        debug: print the raw response.

    Returns:
        The access token as a string (`"offline-token"` in offline mode).

    Raises:
        NotImplementedError: for any other `grant_type`.
        requests.exceptions.HTTPError: with an explanation when the token is refused,
            e.g. because of a wrong client secret.
    """
    if offline.is_enabled():
        return offline.TOKEN
    applicationDetails = {}
    applicationDetails["grant_type"] = (None, grant_type)
    if grant_type == "client_credentials":
        applicationDetails["client_id"] = (None, "hgtd-api-client")
        applicationDetails["client_secret"] = (None, _load_client_secret())
        applicationDetails["audience"] = (None, "webframeworks-paas-hgtddb")
        url_to_use = access_token_url
    else:
        raise NotImplementedError(
            "Error: hgtddb-api does only accept grant_type = 'client_credentials'"
        )
    headers = {"content-type": "application/x-www-form-urlencoded"}

    try:
        request = requests.post(url_to_use, data=applicationDetails, headers=headers)
        request.raise_for_status()
        if debug:
            print(request.text)
        return json.loads(request.text)["access_token"]
    except requests.exceptions.HTTPError as errh:
        if debug:
            print("Http Error:", errh)
            print(">> response body:", getattr(errh.response, "text", "<none>"))
        raise requests.exceptions.HTTPError(_token_error_message(errh)) from errh
    except requests.exceptions.ConnectionError as errc:
        if debug:
            print("Error Connecting:", errc)
        raise requests.exceptions.ConnectionError("Error Connecting:", errc)
    except requests.exceptions.Timeout as errt:
        if debug:
            print("Timeout Error:", errt)
        raise requests.exceptions.Timeout("Timeout Error:", errt)
    except requests.exceptions.RequestException as err:
        if debug:
            print("OOps: Something Else", err)
        raise requests.exceptions.RequestException("OOps: Something Else", err)
    except RuntimeError as err:
        if debug:
            print("RuntimeError", err)
        raise RuntimeError(err)


def get_user(us, pw, to, debug=False):
    """Log in a user with CERN SSO and return the user name the ProdDB records writes under.

    Args:
        us: CERN user name.
        pw: password.
        to: 6-digit two-factor code, or `""` without 2FA.
        debug: print the user info response.

    Returns:
        `(user_name, response_text)`, e.g. `("jdoe", "200, OK")`. Offline, any password
        is accepted and the given user name is returned.

    Raises:
        requests.exceptions.HTTPError: for wrong credentials.
    """
    if offline.is_enabled():
        # any password is accepted; the user name is only recorded on writes
        return (str(us).strip() or offline.OFFLINE_USER), "200, OK (offline)"
    try:
        # get an access token
        request = requests.post(
            keycloak_endpoint,
            data={
                "grant_type": "password",
                "scope": "openid",
                "client_id": client_id,
                "client_secret": client_secret,
                "password": pw,
                "username": us,
                "totp": to,
            },
        )
        request.raise_for_status()
        access_token = request.json()["access_token"]
        # use access token to talk to userinfo endpoint
        request = requests.post(userinfo_endpoint, data={"access_token": access_token})
        request.raise_for_status()
        if debug:
            print(request.text)
        return request.json()["cern_upn"], f"{request.status_code}, {request.reason}"
    except requests.exceptions.HTTPError as errh:
        if debug:
            print("Http Error:", errh)
        raise requests.exceptions.HTTPError("Http Error:", errh)
    except requests.exceptions.ConnectionError as errc:
        if debug:
            print("Error Connecting:", errc)
        raise requests.exceptions.ConnectionError("Error Connecting:", errc)
    except requests.exceptions.Timeout as errt:
        if debug:
            print("Timeout Error:", errt)
        raise requests.exceptions.Timeout("Timeout Error:", errt)
    except requests.exceptions.RequestException as err:
        if debug:
            print("OOps: Something Else", err)
        raise requests.exceptions.RequestException("OOps: Something Else", err)


def authenticate(u_name, pw, totp, local_folder):
    """Log in a user and store a fresh access token in the local folder.

    The token is written to a file named after the user in `local_folder`, replacing an
    earlier one, so that later runs can find it with `test_for_existing_token_file`.

    Args:
        u_name: CERN user name.
        pw: password.
        totp: 6-digit two-factor code, or `""`.
        local_folder: folder for the token file (a `pathlib.Path`).

    Raises:
        RuntimeError: if the login failed.
    """
    try:
        auth_user, last_responseText = get_user(u_name, pw, totp)
    except (
        requests.exceptions.HTTPError,
        requests.exceptions.ConnectionError,
        requests.exceptions.Timeout,
        requests.exceptions.RequestException,
        ValueError,
    ) as e:
        last_responseText = str(e)

    if last_responseText[:2] != "20":
        print("[ERROR] New user could not be authenticated." + f"\n{last_responseText}")
        raise RuntimeError("User authentication failed")
    else:
        print(
            "[INFO] "
            + "User authenticated."
            + "\nPreparing an access token, valid for the next 480 minutes."
        )
        token = get_access_token()
        # write token and valid user name to localFolder,
        # this overwrites if a previous one existed
        token_path = local_folder / _token_filename(u_name)
        with open(token_path, "w") as outfile:
            outfile.write(token)


def test_for_existing_token_file(username, local_folder):
    """check the existance of token file and that its last modification was not too long ago
    not strictly respecting actual lifetime of token, but timedelta of 480min (one work day)
    """
    token_path = local_folder / _token_filename(username)
    if token_path.is_file():
        if datetime.datetime.now() - datetime.datetime.fromtimestamp(
            token_path.stat().st_mtime
        ) < datetime.timedelta(minutes=480):
            return True
        else:
            return False
    return False


def user_auth_cli(username, local_folder):
    """Make sure a command-line user is logged in, asking for password and 2FA code if needed.

    If a token file for `username` exists in `local_folder`, nothing is asked. Offline,
    no login is needed and a short note is printed.

    Args:
        username: CERN user name; also recorded as `record_insertion_user` on writes.
        local_folder: folder holding the token files, see `resolve_local_folder`.

    Raises:
        RuntimeError: if the login failed.
    """
    if offline.is_enabled():
        print(f"[OFFLINE] no login needed, writes are recorded as user {username!r}")
        return
    # get existing token, search through the db folder to get file with username as filename
    # if existing user file found, get DB token, otherwise let user re-auth
    if not test_for_existing_token_file(username, local_folder):
        # authenticate user, request input from CLI
        password = getpass.getpass("Type password, confirm with [Enter]: ")
        sixdigit = input(
            "Type 6-digit verification code if you have 2FA setup. Confirm with [Enter]: "
        )

        authenticate(username, password, sixdigit, local_folder)


def fetch_information(endpoint, authorized=True, debug=False, existing_token=None):
    """GET an endpoint of the ProdDB API and return the decoded JSON.

    Args:
        endpoint: path below the API prefix, e.g. `"/part/28833/"` or
            `"/childslist/28833/"`.
        authorized: send an access token (needed for all ProdDB data).
        debug: print the HTTP status.
        existing_token: reuse this token instead of requesting a new one.

    Returns:
        `(data, response_text)`, e.g. `({"part_id": 28833, ...}, "200, OK")`.

    Raises:
        requests.exceptions.RequestException: HTTP, connection or timeout errors.

    Examples:
        >>> part, status = fetch_information("/part/28833/")
        >>> part["serial_number"]
    """
    if offline.is_enabled():
        return offline.backend().get(endpoint)
    # https://stackoverflow.com/a/47007419
    try:
        headers = {"content-type": "application/json"}
        if authorized:
            access_token = get_access_token() if existing_token is None else existing_token
            headers["Authorization"] = "Bearer " + access_token
        request = requests.get(protectedApiUrlPrefix + endpoint, timeout=600, headers=headers)
        request.raise_for_status()
        if debug:
            print(">> GET response:", request.status_code, request.reason)
        return json.loads(request.text), f"{request.status_code}, {request.reason}"
    except requests.exceptions.HTTPError as errh:
        if debug:
            print("Http Error:", errh)
        raise requests.exceptions.HTTPError("Http Error:", errh)
    except requests.exceptions.ConnectionError as errc:
        if debug:
            print("Error Connecting:", errc)
        raise requests.exceptions.ConnectionError("Error Connecting:", errc)
    except requests.exceptions.Timeout as errt:
        if debug:
            print("Timeout Error:", errt)
        raise requests.exceptions.Timeout("Timeout Error:", errt)
    except requests.exceptions.RequestException as err:
        if debug:
            print("OOps: Something Else", err)
        raise requests.exceptions.RequestException("OOps: Something Else", err)
    except RuntimeError as err:
        if debug:
            print("RuntimeError", err)
        raise RuntimeError(err)


def post_information(
    endpoint,
    payload,
    authorized=True,
    debug=False,
    dryrun=False,
    content_type="application/json",
    files_payload=None,
    existing_token=None,
):
    """POST a payload to an endpoint of the ProdDB API, e.g. a new relation or part.

    Args:
        endpoint: path below the API prefix, e.g. `"/partstreelist"` for a relation.
        payload: the record to create, e.g. `{"part": 123, "part_parent": 456,
            "position": "HV", "is_record_deleted": "F",
            "record_insertion_user": "jdoe"}`.
        authorized: send an access token.
        debug: print the payload and the HTTP status.
        dryrun: only print endpoint and payload; nothing is sent and `None` is returned.
        content_type: `"application/json"` or `"multipart/form-data"` (file uploads).
        files_payload: files for `multipart/form-data` requests.
        existing_token: reuse this token instead of requesting a new one.

    Returns:
        The response text, e.g. `"201, Created"`, or `None` in a dry run.

    Raises:
        requests.exceptions.RequestException: HTTP, connection or timeout errors.
        NotImplementedError: for other content types.
    """
    if debug:
        pprint(payload)
    if not dryrun:
        if offline.is_enabled():
            return offline.backend().post(endpoint, payload, files=files_payload)
        try:
            if content_type == "application/json":
                headers = {"content-type": "application/json"}
            elif content_type == "multipart/form-data":
                # we don't need to add , 'content-type': 'multipart/form-data' because it is used implicitly
                headers = {}
            else:
                raise NotImplementedError("This content-type is not implemented.")
            if authorized:
                access_token = get_access_token() if existing_token is None else existing_token
                headers["Authorization"] = "Bearer " + access_token
            if content_type == "application/json":
                response = requests.post(
                    protectedApiUrlPrefix + endpoint,
                    data=json.dumps(payload),
                    headers=headers,
                )
            elif content_type == "multipart/form-data":
                response = requests.post(
                    protectedApiUrlPrefix + endpoint,
                    files=files_payload or {},
                    data=payload,
                    headers=headers,
                )
            response.raise_for_status()
            if debug:
                print(">> POST response:", response.status_code, response.reason)
            return f"{response.status_code}, {response.reason}"
        except requests.exceptions.HTTPError as errh:
            if debug:
                print("Http Error:", errh)
            raise requests.exceptions.HTTPError("Http Error:", errh)
        except requests.exceptions.ConnectionError as errc:
            if debug:
                print("Error Connecting:", errc)
            raise requests.exceptions.ConnectionError("Error Connecting:", errc)
        except requests.exceptions.Timeout as errt:
            if debug:
                print("Timeout Error:", errt)
            raise requests.exceptions.Timeout("Timeout Error:", errt)
        except requests.exceptions.RequestException as err:
            if debug:
                print("OOps: Something Else", err)
            raise requests.exceptions.RequestException("OOps: Something Else", err)
        except RuntimeError as err:
            if debug:
                print("RuntimeError", err)
            raise RuntimeError(err)
    else:
        print(">>> Dryrun post operation with endpoint", endpoint)
        print(">>> and payload", payload)


def put_information(
    endpoint,
    payload,
    authorized=True,
    debug=False,
    dryrun=False,
    content_type="application/json",
    files_payload=None,
    existing_token=None,
):
    """PUT (update) a record of the ProdDB API, e.g. a part or a shipment.

    Same arguments and return value as `post_information`; `endpoint` names the record,
    e.g. `"/part/123/"` or `"/shipment/45/"`.
    """
    if debug:
        pprint(payload)
    if not dryrun:
        if offline.is_enabled():
            return offline.backend().put(endpoint, payload, files=files_payload)
        try:
            if content_type == "application/json":
                headers = {"content-type": "application/json"}
            elif content_type == "multipart/form-data":
                headers = {}
            else:
                raise NotImplementedError("This content-type is not implemented.")
            if authorized:
                access_token = get_access_token() if existing_token is None else existing_token
                headers["Authorization"] = "Bearer " + access_token
            if content_type == "application/json":
                response = requests.put(
                    protectedApiUrlPrefix + endpoint,
                    data=json.dumps(payload),
                    headers=headers,
                )
            elif content_type == "multipart/form-data":
                response = requests.put(
                    protectedApiUrlPrefix + endpoint,
                    files=files_payload or {},
                    data=payload,
                    headers=headers,
                )
            response.raise_for_status()
            if debug:
                print(">> PUT response:", response.status_code, response.reason)
            return f"{response.status_code}, {response.reason}"
        except requests.exceptions.HTTPError as errh:
            if debug:
                print("Http Error:", errh)
            raise requests.exceptions.HTTPError("Http Error:", errh)
        except requests.exceptions.ConnectionError as errc:
            if debug:
                print("Error Connecting:", errc)
            raise requests.exceptions.ConnectionError("Error Connecting:", errc)
        except requests.exceptions.Timeout as errt:
            if debug:
                print("Timeout Error:", errt)
            raise requests.exceptions.Timeout("Timeout Error:", errt)
        except requests.exceptions.RequestException as err:
            if debug:
                print("OOps: Something Else", err)
            raise requests.exceptions.RequestException("OOps: Something Else", err)
        except RuntimeError as err:
            if debug:
                print("RuntimeError", err)
            raise RuntimeError(err)
    else:
        print(">>> Dryrun put operation with endpoint", endpoint)
        print(">>> and payload", payload)


def delete_information(endpoint, authorized=True, debug=False, dryrun=False, existing_token=None):
    """DELETE a record of the ProdDB API, e.g. a relation with `"/partstreedelete/<id>/"`.

    Args:
        endpoint: path of the record to delete.
        authorized: send an access token.
        debug: print the HTTP status.
        dryrun: only print the endpoint; nothing is deleted and `None` is returned.
        existing_token: reuse this token instead of requesting a new one.

    Returns:
        The response text, e.g. `"200, OK"`, or `None` in a dry run.

    Raises:
        requests.exceptions.RequestException: HTTP, connection or timeout errors.
    """
    if not dryrun:
        if offline.is_enabled():
            return offline.backend().delete(endpoint)
        try:
            headers = {"content-type": "application/json"}
            if authorized:
                access_token = get_access_token() if existing_token is None else existing_token
                headers["Authorization"] = "Bearer " + access_token
            response = requests.delete(protectedApiUrlPrefix + endpoint, headers=headers)
            response.raise_for_status()
            if debug:
                print(">> DELETE response:", response.status_code, response.reason)
            return f"{response.status_code}, {response.reason}"
        except requests.exceptions.HTTPError as errh:
            if debug:
                print("Http Error:", errh)
            raise requests.exceptions.HTTPError("Http Error:", errh)
        except requests.exceptions.ConnectionError as errc:
            if debug:
                print("Error Connecting:", errc)
            raise requests.exceptions.ConnectionError("Error Connecting:", errc)
        except requests.exceptions.Timeout as errt:
            if debug:
                print("Timeout Error:", errt)
            raise requests.exceptions.Timeout("Timeout Error:", errt)
        except requests.exceptions.RequestException as err:
            if debug:
                print("OOps: Something Else", err)
            raise requests.exceptions.RequestException("OOps: Something Else", err)
        except RuntimeError as err:
            if debug:
                print("RuntimeError", err)
            raise RuntimeError(err)
    else:
        print(">>> Dryrun delete operation with endpoint", endpoint)
