# Debug Client Secret

On some operating systems and with users possibly saving / editing the client secret with application software such as text editors, additional "invisible" characters may end up in the file, which breaks any requests to the DB. The wrong content leads to Unauthorized errors, e.g.

```
requests.exceptions.HTTPError: 401 Client Error: Unauthorized for url: https://auth.cern.ch/auth/realms/cern/api-access/token
```

To understand if the content of the secret file is at fault for a given user, ask them to debug their secret file using the entry point

```
debug-client-secret
```

A good secret should report

```
has BOM: False | has CR: False | has quote: False | has space: False
```

With unexpected extra characters, we can debug further and make the api part resolve the content into the raw string we actually need.

*Last updated: {{ last_updated }}*
