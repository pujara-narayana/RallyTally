# RallyTally

Record a tennis or soccer match with your friends' iPhones, press stop, and get stats and multi-angle highlights.

**Status:** the backend is built, tested and live. The tools to train the ball model work, and a first experimental
model has been tested on a real match. A small iPhone app tests whether a phone can do all of this during a match. The
real app and share web page are not started.

| Folder | What it is |
|---|---|
| [backend/](backend) | Accounts, matches, clips and share links (Supabase + Cloudflare R2) |
| [ml/](ml) | Trains the model that finds the ball |
| [ios/](ios) | Court Test: the iPhone test app |
| [RallyCore/](RallyCore) | Rules and math shared by all iPhone code |
| [docs/filming-guide.md](docs/filming-guide.md) | How to film matches for training |
| [docs/architecture.md](docs/architecture.md) | How the whole system fits together |
| [docs/backend-api.md](docs/backend-api.md) | Every backend call the app can make, and how to go live |

## Run the backend

You need Docker, the [Supabase CLI](https://supabase.com/docs/guides/local-development) and [Deno](https://deno.com). On a Mac:

```sh
brew install supabase/tap/supabase deno colima docker
colima start --cpu 4 --memory 6
```

Then:

```sh
backend/scripts/start.sh          # start everything at http://127.0.0.1:54321
backend/scripts/test.sh           # run every check
backend/scripts/test.sh --clean   # the same, after rebuilding the local database
backend/scripts/stop.sh           # stop; the local database is kept
STUDIO=1 backend/scripts/start.sh # also start a database browser at http://127.0.0.1:54323
```

If the backend is already running, stop it before starting it with `STUDIO=1`.

After a `--clean` run, you can sign in as `alex@example.com`, `priya@example.com` or `sam@example.com` with the
password `rallytally-local`. These accounts only exist on your computer.

## License

[Apache-2.0](LICENSE)
