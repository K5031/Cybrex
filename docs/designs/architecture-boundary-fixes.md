# Architecture boundary fixes

**Status: Implemented.** These corrections follow the repository architecture audit.

The runtime continues to route opaque, module-defined protocols. Bundled UI
subscriptions decode only presentation variants they understand; an unknown or
malformed variant is ignored with a local diagnostic so one extension cannot
disable later updates. The decoder derives known variants from the published
presentation unions.
The conversation protocol remains extensible without a new runtime catalogue.

The inference and context `configuration` results declare their required public
fields instead of accepting any dictionary. Their protocol versions advance to 2
together with the bundled providers and consumers; independently authored
providers must update their declarations and returned data. Composition rejects
mixed definitions under the same protocol name before activation.

Conversation turns run when submitted through the protocol even without a UI
attachment. Presentation events can be observed by any declared subscriber;
connecting a UI is only for snapshot replay and interactive permission prompts.
Without a connected UI, prompts requiring confirmation are denied.

Bundled user file defaults (credentials, memory, model files, and prompt) live
in internal shared code rather than the application configuration loader. The
configuration module retains its existing imports and path behavior for users.
Bootstrap validates permission rules through the public runtime API and cleans
up unstarted module instances through their lifecycle `stop()` hook.

These changes do not add module categories, runtime-owned assistant vocabulary,
peer-module imports, or alternate routing paths. They preserve existing
configuration identities, credential paths, and memory files.
