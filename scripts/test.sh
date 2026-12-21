#!/bin/sh
set -eu

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
PYTHON=${PYTHON:-python3}

usage() {
    cat <<'EOF'
Usage:
  sh scripts/test.sh                 Run the full local quality gate
  sh scripts/test.sh core [filter]
  sh scripts/test.sh semantic [filter]
  sh scripts/test.sh syntax [filter]
  sh scripts/test.sh transpile [filter]
  sh scripts/test.sh lsp
  sh scripts/test.sh import
  sh scripts/test.sh unit
  sh scripts/test.sh canaries [project]  Opt-in: build the downstream projects
  sh scripts/test.sh race [filter]       Opt-in: runtime tests under the Go race detector
  sh scripts/test.sh editor              Opt-in: the editor extension's tests (needs Node/npm)
EOF
}

# The Lam unit tests of the compiler's modules (compiler/tests/unit/test_*.lam):
# each is built with the compiler of this checkout and run from the root.
run_lam_unit_tests() {
    mkdir -p "$ROOT/build/unit"
    for test in "$ROOT"/compiler/tests/unit/test_*.lam; do
        name=$(basename "$test" .lam)
        (cd "$ROOT/compiler" && "$ROOT/lamc" build "tests/unit/$name.lam" -o "$ROOT/build/unit/$name")
        (cd "$ROOT" && "$ROOT/build/unit/$name")
    done
}

run_suite() {
    suite=$1
    filter=${2:-}

    case "$suite" in
        core)
            if [ -n "$filter" ]; then
                "$PYTHON" tests/tests/run_tests.py --filter "$filter"
            else
                "$PYTHON" tests/tests/run_tests.py
            fi
            ;;
        semantic)
            if [ -n "$filter" ]; then
                "$PYTHON" tests/semantic/run_semantic_tests.py --filter "$filter"
            else
                "$PYTHON" tests/semantic/run_semantic_tests.py
            fi
            ;;
        syntax)
            if [ -n "$filter" ]; then
                "$PYTHON" tests/syntax/run_syntax_tests.py --filter "$filter"
            else
                "$PYTHON" tests/syntax/run_syntax_tests.py
            fi
            ;;
        transpile)
            if [ -n "$filter" ]; then
                "$PYTHON" tests/transpilation/run_transpilation_tests.py --filter "$filter"
            else
                "$PYTHON" tests/transpilation/run_transpilation_tests.py
            fi
            ;;
        lsp)
            if [ -n "$filter" ]; then
                echo "error: lsp suite does not support filters" >&2
                usage >&2
                exit 2
            fi
            "$PYTHON" tests/lsp/test_lsp.py
            ;;
        import)
            if [ -n "$filter" ]; then
                echo "error: import suite does not support filters" >&2
                usage >&2
                exit 2
            fi
            "$PYTHON" tests/import_resolution/run_import_resolution_tests.py
            ;;
        unit)
            if [ -n "$filter" ]; then
                echo "error: unit suite does not support filters" >&2
                usage >&2
                exit 2
            fi
            "$PYTHON" tests/tests/test_semantic_warnings.py
            "$PYTHON" tests/tests/test_lowering_contracts.py
            "$PYTHON" tests/tests/test_operator_precedence.py
            "$PYTHON" tests/tests/test_async_unretrieved.py
            "$PYTHON" tests/tests/test_none_uncaught.py
            "$PYTHON" tests/tests/test_runtime_panics.py
            "$PYTHON" tests/tests/test_compiler_crash_guard.py
            "$PYTHON" tests/tests/test_strict_mode.py
            "$PYTHON" tests/tests/test_formatter.py
            "$PYTHON" tests/tests/test_formatter_roundtrip.py
            "$PYTHON" tests/tests/test_doc_comments.py
            "$PYTHON" tests/tests/test_doc_examples.py
            "$PYTHON" tests/tests/test_website_consistency.py
            "$PYTHON" tests/tests/test_vscode_grammar.py
            "$PYTHON" tests/tests/test_go_dependency_diagnostics.py
            "$PYTHON" tests/tests/test_go_error_mapping.py
            "$PYTHON" tests/tests/test_generated_go_contracts.py
            "$PYTHON" tests/tests/test_stdlib_process_env.py
            "$PYTHON" tests/tests/test_html_sanitize_fuzz.py
            "$PYTHON" tests/tests/test_markup_race.py
            "$PYTHON" tests/tests/test_generator_race.py
            "$PYTHON" tests/tests/test_generator_lowering_fuzz.py
            "$PYTHON" tests/tests/test_doctor.py
            "$PYTHON" tests/tests/test_lib_run.py
            "$PYTHON" tests/tests/test_dev_cli.py
            "$PYTHON" tests/tests/test_install_script.py
            "$PYTHON" tests/tests/test_migrate_cli.py
            "$PYTHON" tests/tests/test_github_lams3_install.py
            "$PYTHON" tests/tests/test_install_cli.py
            "$PYTHON" tests/tests/test_install_security.py
            "$PYTHON" tests/tests/test_tidy_verify.py
            "$PYTHON" tests/tests/test_replace_workspace.py
            "$PYTHON" tests/tests/test_init_introspection.py
            "$PYTHON" tests/tests/test_extlibs_resolution.py
            "$PYTHON" tests/tests/test_dependency_crash.py
            "$PYTHON" tests/tests/test_cache_integration.py
            "$PYTHON" tests/tests/test_scoped_imports.py
            "$PYTHON" tests/tests/test_timings.py
            "$PYTHON" tests/tests/test_parallel_build.py
            "$PYTHON" tests/tests/test_cache_prune.py
            "$PYTHON" tests/tests/test_cache_permissions.py
            "$PYTHON" tests/tests/test_markup_tables.py
            "$PYTHON" tests/tests/test_go_pgo.py
            "$PYTHON" -m pytest tests/tests/test_collection_context_fuzz.py tests/tests/test_random_program_fuzz.py -q
            run_lam_unit_tests
            ;;
        canaries)
            if [ -n "$filter" ]; then
                "$PYTHON" tests/tests/test_canaries.py --only "$filter"
            else
                "$PYTHON" tests/tests/test_canaries.py
            fi
            ;;
        race)
            PYTHON="$PYTHON" sh scripts/race.sh ${filter:+"$filter"}
            ;;
        editor)
            (
                cd vs-code-extension/lammergeier-lang
                [ -d node_modules ] || npm ci --no-audit --no-fund
                LAMMERGEIER_LSP_BIN=${LAMMERGEIER_LSP_BIN:-"$ROOT/build/lammergeier-lsp"} npm test
            )
            ;;
        *)
            echo "error: unknown test suite '$suite'" >&2
            usage >&2
            exit 2
            ;;
    esac
}

cd "$ROOT"

if [ "$#" -eq 0 ]; then
    run_suite semantic
    run_suite syntax
    run_suite transpile
    run_suite lsp
    run_suite import
    run_suite unit
    run_suite core
    exit 0
fi

if [ "$#" -gt 2 ]; then
    echo "error: too many arguments" >&2
    usage >&2
    exit 2
fi

run_suite "$1" "${2:-}"
