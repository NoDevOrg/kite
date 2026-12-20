// Runs kite.wasm under Node's WASI: `node kite.mjs check todos.kite`. It takes the arguments of kite, and
// exits with its status. kite.wasm is next to this file, or at the path in KITE_WASM. The program can read
// and write any file that Node can, because Node's WASI is no sandbox.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

// Node 22 crashes with a segmentation fault in this module, so it is refused. Node 24 and 25 run it.
if (Number(process.versions.node.split('.')[0]) < 24) {
  console.error(`kite: this needs Node 24 or later, and this is Node ${process.versions.node}`);
  process.exit(2);
}

// Node prints a warning that WASI is experimental, which would go to stderr of every run.
process.removeAllListeners('warning');
const { WASI } = await import('node:wasi');

const path = process.env.KITE_WASM ?? fileURLToPath(new URL('kite.wasm', import.meta.url));
const wasi = new WASI({
  version: 'preview1',
  args: ['kite', ...process.argv.slice(2)],
  env: {},
  // Absolute paths start at the root and relative ones at the working folder, and a relative path can't go up out
  // of it. The order matters: with "." first, a relative path fails.
  preopens: { '/': '/', '.': process.cwd() },
  returnOnExit: true,
});
const { instance } = await WebAssembly.instantiate(readFileSync(path), wasi.getImportObject());
process.exitCode = wasi.start(instance);
