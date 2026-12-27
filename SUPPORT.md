# Support

Start with the README quickstart, `ARCHITECTURE.md` and the guides in `docs/`.

## Before opening an issue

- Try the local practice targets or set `REDCELL_RUN_MODE=sim` to check whether the problem is in the stack or in a live run.
- For the dev stack, run `make ps` and check `make logs` for the service that failed. For the self-host deploy, change to your actual installation directory first (the default is `~/redcell`; if you chose a custom directory during installation, use that path instead), then run `docker compose ps` and `docker compose logs -f`. For the host setup, check the output in the terminal where the app is running.
- Note whether you used the dev stack, the host setup or the self-host deploy.

## What to include

- Your operating system and Docker version.
- The model provider you configured, without any API key.
- The step where the run stopped and the relevant log lines, with secrets, target details and credentials removed.
- What you expected to happen.

Only test systems you own or are clearly authorised to test. Do not share findings from a real engagement in a public issue.

## Security reports

Report security issues privately through `SECURITY.md`, not in public issues.
