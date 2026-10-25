"""Built-in package identities. Names are discovery metadata, not categories."""

BUILTINS = {
    f"kayden.{name}": f"kayden.modules.{name}:Module"
    for name in (
        "chatgpt", "deepseek", "openai", "llama_cpp", "cloud_context",
        "local_context", "continuity", "native_action", "tui", "qt", "tauri",
        "dictation", "whisper", "terminal_input", "kokoro", "terminal_output",
        "clock", "calculator", "filesystem", "web_fetch", "web_exa",
        "web_searxng", "tools_service", "conversation",
    )
}
