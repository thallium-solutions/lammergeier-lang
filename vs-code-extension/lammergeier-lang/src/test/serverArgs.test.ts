// Node's test runner (`npm test`): the settings → lammergeier-lsp options
// mapping, the settings declared in package.json, and the real server
// accepting the options (LAMMERGEIER_LSP_BIN, else the checkout's build).
import { test } from 'node:test';
import * as assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { LIMIT_SETTINGS, RESTART_SETTINGS, serverArgs, SettingReader } from '../serverArgs';

function reader(values: Record<string, unknown>): SettingReader {
    return <T>(key: string, fallback: T) => (key in values ? (values[key] as T) : fallback);
}

const EXTENSION = path.resolve(__dirname, '..', '..');
const SERVER = process.env.LAMMERGEIER_LSP_BIN || path.resolve(EXTENSION, '..', '..', 'build', 'lammergeier-lsp');

test('no setting: no option', () => {
    assert.deepEqual(serverArgs(reader({})), []);
});

test('each limit setting gives its option, trimmed; empty ones are skipped; lsp.args last', () => {
    const args = serverArgs(reader({
        'lsp.maxDocumentSize': ' 4MiB ',
        'lsp.maxMessageSize': '',
        'lsp.maxHeaderSize': '128KiB',
        'lsp.maxJsonDepth': 'unlimited',
        'lsp.args': ['--max-message-size', '64MiB'],
    }));
    assert.deepEqual(args, [
        '--max-document-size', '4MiB',
        '--max-header-size', '128KiB',
        '--max-json-depth', 'unlimited',
        '--max-message-size', '64MiB',
    ]);
});

test('package.json declares every setting, and a change of a limit restarts the server', () => {
    const manifest = JSON.parse(fs.readFileSync(path.join(EXTENSION, 'package.json'), 'utf8'));
    const properties = manifest.contributes.configuration.properties;
    for (const setting of RESTART_SETTINGS) {
        assert.ok(`lammergeier.${setting}` in properties, `lammergeier.${setting} is declared`);
    }
    for (const [setting, option] of LIMIT_SETTINGS) {
        assert.equal(properties[`lammergeier.${setting}`].type, 'string');
        assert.ok(properties[`lammergeier.${setting}`].markdownDescription.includes(option), `${setting} names ${option}`);
        assert.ok(RESTART_SETTINGS.includes(setting));
    }
});

test('lammergeier-lsp accepts the options and refuses a bad value', { skip: !fs.existsSync(SERVER) && `no server at ${SERVER}` }, () => {
    const good = serverArgs(reader({
        'lsp.maxDocumentSize': '4MiB',
        'lsp.maxMessageSize': '64MiB',
        'lsp.maxHeaderSize': '128KiB',
        'lsp.maxJsonDepth': '1024',
    }));
    // The end of input ends a server that started: status 0.
    const started = spawnSync(SERVER, good, { input: '', encoding: 'utf8', timeout: 30000 });
    assert.equal(started.status, 0, started.stderr);
    const bad = spawnSync(SERVER, serverArgs(reader({ 'lsp.maxDocumentSize': 'huge' })), { input: '', encoding: 'utf8', timeout: 30000 });
    assert.equal(bad.status, 2);
    assert.match(bad.stderr, /--max-document-size: invalid size 'huge'/);
});
