# Kayden module starters

These three installable modules use ordinary Python entry points and the
published `kayden_runtime` and `kayden.protocols` APIs. They do not import
another module's implementation or `kayden.support`.

From the repository root, with Kayden installed in the active environment:

```bash
python -m pip install -e ./examples/modules
kayden module check starter.greeting
kayden module check starter.hello_tool
kayden module check starter.toggle_control
python -m kayden_starter.request_provider
```

The last command prints `Hello, Ada.` without starting the assistant.

To try the tool and control in Kayden, add these packages to your existing
`modules` list in `config.toml`:

```toml
"starter.hello_tool",
"starter.toggle_control",
```

Keep the existing `kayden.tools_service`, action, conversation, and frontend
modules enabled. The tool becomes model-callable; the toggle appears in
frontends that support generic controls. If you use the TUI, `/controls` lists
available controls.

Each `src/kayden_starter/*.py` file is independent. Copy one as a starting
point and give its package, protocol, and contribution IDs your own names.
The adjacent `*.module.toml` files advertise protocol compatibility without
executing the modules. After changing declarations, regenerate the matching
manifest, for example:

```bash
kayden module manifest starter.greeting --output examples/modules/src/kayden_starter/request_provider.module.toml
```

This command constructs and stops the module; normal discovery only reads its
manifest. Include the manifest in your package data when copying an example.
