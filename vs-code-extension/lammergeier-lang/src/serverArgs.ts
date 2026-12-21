// The language server's command line from the extension's settings, kept
// apart from the vscode API so that it can be tested with Node alone
// (src/test/serverArgs.test.ts).

// The limit settings and the lammergeier-lsp options they set
// (`lammergeier-lsp --help`, docs/installation.md §5.1).
export const LIMIT_SETTINGS: ReadonlyArray<readonly [string, string]> = [
    ['lsp.maxDocumentSize', '--max-document-size'],
    ['lsp.maxMessageSize', '--max-message-size'],
    ['lsp.maxHeaderSize', '--max-header-size'],
    ['lsp.maxJsonDepth', '--max-json-depth'],
];

// The settings whose change restarts the server.
export const RESTART_SETTINGS: ReadonlyArray<string> = [
    'lsp.enabled',
    'lsp.path',
    'lsp.args',
    ...LIMIT_SETTINGS.map(([setting]) => setting),
    'lsp.logFile',
    'lsp.suppressExpectedDiagnostics',
];

// Reads a `lammergeier.*` setting (`workspace.getConfiguration('lammergeier').get`).
export type SettingReader = <T>(key: string, fallback: T) => T | undefined;

// The options of the limits that are set (an empty setting keeps the
// server's default), then the extra `lammergeier.lsp.args`.
export function serverArgs(get: SettingReader): string[] {
    const args: string[] = [];
    for (const [setting, option] of LIMIT_SETTINGS) {
        const value = (get<string>(setting, '') ?? '').trim();
        if (value) args.push(option, value);
    }
    args.push(...(get<string[]>('lsp.args', []) ?? []));
    return args;
}
