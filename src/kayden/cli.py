from kayden.support.audio import audio_diagnostics
from kayden.application.host import Runtime
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
import traceback
import warnings

warnings.filterwarnings("ignore")


def _doctor():
    facts = audio_diagnostics()
    print("Kayden voice diagnostics")
    print(f"Microphones: {', '.join(facts['input']) or 'none'}")
    print(f"Default microphone: {facts.get('input_default')}")
    print(f"Outputs: {', '.join(facts['output']) or 'none'}")
    print(f"Default output: {facts.get('output_default')}")
    for error in facts["errors"]:
        print(f"Error: {error}")
    if not facts["input"] and not facts["output"]:
        print("No audio devices are visible to this process.")
        return 1
    return 0


def _check_module(package, options_text, config_path, verbose=False):
    from kayden.application.module_check import check_configured_module, check_module

    try:
        if config_path:
            if options_text is not None:
                raise ValueError("--options cannot be combined with --config; edit the config entry")
            report = check_configured_module(package, config_path)
        else:
            options = json.loads(options_text) if options_text is not None else {}
            if not isinstance(options, dict):
                raise ValueError("--options must be a JSON object")
            report = check_module(package, options)
    except Exception as error:
        print(f"Module check failed for {package}: {error}", file=sys.stderr)
        if verbose:
            traceback.print_exc()
        return 1
    print(f"Module check passed: {report['package']}")
    print(f"Offers: {', '.join(report['offers']) or 'none'}")
    print("Requires: " + (", ".join(f"{alias} → {name}" for alias, name in report["requirements"]) or "none"))
    print(f"Tools: {', '.join(report['tools']) or 'none'}")
    print(f"Scope: {report['scope']}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="kayden")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("doctor", help="inspect voice/audio support")
    module = commands.add_parser("module", help="module development commands")
    module_commands = module.add_subparsers(dest="module_command", required=True)
    check = module_commands.add_parser("check", help="validate an installed module without starting Kayden")
    check.add_argument("package", help="installed kayden.modules entry-point ID")
    check.add_argument("--options", help="constructor options as a JSON object")
    check.add_argument("--config", help="also validate real composition in this TOML config")
    check.add_argument("--verbose", action="store_true", help="show a traceback when validation fails")
    manifest = module_commands.add_parser(
        "manifest", help="generate a manifest from an installed module (runs its constructor)"
    )
    manifest.add_argument("package", help="installed kayden.modules entry-point ID")
    manifest.add_argument("--options", help="constructor options as a JSON object")
    manifest.add_argument("--output", help="write TOML to this file instead of stdout")
    args = parser.parse_args(argv)
    if args.command == "doctor":
        return _doctor()
    if args.command == "module":
        if args.module_command == "manifest":
            from kayden.application.manifests import manifest_toml
            from kayden.application.module_check import generate_manifest
            try:
                options = json.loads(args.options) if args.options is not None else {}
                if not isinstance(options, dict):
                    raise ValueError("--options must be a JSON object")
                # Constructor diagnostics must not contaminate TOML on stdout.
                with redirect_stdout(sys.stderr):
                    text = manifest_toml(generate_manifest(args.package, options))
                if args.output:
                    Path(args.output).write_text(text, encoding="utf-8")
                else:
                    print(text, end="")
            except Exception as error:
                print(f"Manifest generation failed for {args.package}: {error}", file=sys.stderr)
                return 1
            return 0
        return _check_module(args.package, args.options, args.config, args.verbose)
    with Runtime.from_config() as runtime:
        runtime.run()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
