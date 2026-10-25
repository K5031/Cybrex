# Kayden

A modular desktop AI assistant. Modules declare protocols and requirements;
the independently packaged Kayden Runtime connects them.

The application includes a replaceable conversation workflow, inference providers,
memory, tools, text/voice interfaces and optional audio utilities.

For source development, run from the repository root:

```sh
python -m pip install -e ./packages/runtime
python -m pip install -e "./packages/kayden[dev]"
kayden
```

Run the shared test suite with `pytest` from the repository root. For installation,
configuration and architecture documentation, see the repository's root README
and [GitHub project](https://github.com/K5031/Kayden).
