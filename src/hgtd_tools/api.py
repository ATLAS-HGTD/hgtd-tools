import datetime
import getpass
import json
from pathlib import Path
from pprint import pprint

import requests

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


_client_secret_cache = {"path": None, "value": None}


def clear_client_secret_cache():
    """Forget the cached client secret, e.g. after the user edits config_api."""
    _client_secret_cache["path"] = None
    _client_secret_cache["value"] = None


def _read_client_secret(candidate):
    """Read the secret from one candidate file. Raises RuntimeError with a
    helpful message if the file exists but is unusable."""
    try:
        with open(candidate) as secret_file:
            content = secret_file.readline().strip()
    except OSError as e:
        raise RuntimeError(
            f"Found `config_api` at {candidate} but could not read it "
            f"({e}). Please check the file permissions."
        )
    if not content:
        raise RuntimeError(
            f"The file {candidate} exists but is empty. It should "
            f"contain the client secret on its first line."
        )
    for line in content.splitlines():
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


def get_user(us, pw, to, debug=False):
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
        token_path = local_folder / u_name
        with open(token_path, "w") as outfile:
            outfile.write(token)


def test_for_existing_token_file(username, local_folder):
    """check the existance of token file and that its last modification was not too long ago
    not strictly respecting actual lifetime of token, but timedelta of 480min (one work day)
    """
    token_path = local_folder / username
    if token_path.is_file():
        if datetime.datetime.now() - datetime.datetime.fromtimestamp(
            token_path.stat().st_mtime
        ) < datetime.timedelta(minutes=480):
            return True
        else:
            return False
    return False


def user_auth_cli(username, local_folder):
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
    files_payload={},
    existing_token=None,
):
    if debug:
        pprint(payload)
    if not dryrun:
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
                    files=files_payload,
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
    if debug:
        pprint(payload)
    if not dryrun:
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
    if not dryrun:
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
