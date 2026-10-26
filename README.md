# Kayden · [![License](https://img.shields.io/badge/license-Apache_2.0-blue.svg)](LICENSE) [![PyPI](https://img.shields.io/pypi/v/kayden.svg)](https://pypi.org/project/kayden/) [![Tests](https://github.com/K5031/Kayden/actions/workflows/tests.yml/badge.svg?branch=develop)](https://github.com/K5031/Kayden/actions/workflows/tests.yml)

Kayden is a modular AI assistant built on an independent Python runtime.

- **Composable:** Choose your models, memory, tools, and interface. Replace
  compatible modules while Kayden is running.
- **Continuous:** Keep an ongoing conversation with persistent memory,
  context consolidation, and searchable historical summaries.
- **Extensible:** Modules define the protocols they provide and require.
  The runtime handles communication, permissions, and lifecycle.

## Installation

```bash
python -m pip install kayden
```

The default setup uses the terminal interface and DeepSeek. Set
`DEEPSEEK_API_KEY` in your environment, then run `kayden`.

See the [installation guide](docs/guide.md#installation) for source setup,
other model providers, and optional desktop and voice dependencies.

## Documentation

- [Configuration and model providers](docs/guide.md#configuration)
- [Voice input and output](docs/guide.md#voice)
- [Built-in modules](docs/guide.md#built-in-modules)
- [Continuous memory](docs/guide.md#continuous-memory)
- [Runtime module swapping](docs/guide.md#runtime-module-swapping)
- [Writing a module](docs/module-authoring.md)
- [Runtime package](packages/runtime/README.md)
- [Architecture and design](docs/designs/README.md)

## Contributing

Development uses Python 3.15 and the `develop` branch. Start feature branches
from `develop` and target pull requests there; `main` holds validated,
release-ready checkpoints.

Follow the [source setup](docs/guide.md#installation), consult the relevant
[design documents](docs/designs/README.md), and run the checks:

```bash
ruff check packages/runtime/src packages/kayden/src
pytest
```

Report bugs and suggest improvements through
[GitHub issues](https://github.com/K5031/Kayden/issues).

## License

Kayden is [Apache-2.0 licensed](LICENSE).
