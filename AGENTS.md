# Development notes

Run commands from this directory. Use `uv run pytest`, `uv run ruff check .`, and `uv run ruff format --check .` before handing off changes.

See [the development guide](docs/development.md) for the provider contract and [the README](README.md) for user-facing examples. Keep SDK and REST behavior inside provider modules. Keep CLI, MCP, and HTTP behavior aligned through `DataDriver`. Add provider tests with mocked transport and use existing in-memory fixtures for shared or transport behavior. Keep OAuth client secrets and authorized-user JSON out of source control.
