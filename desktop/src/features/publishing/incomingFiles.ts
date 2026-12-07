// Videos another page hands to the Publish page. They wait here until that page is there to take them.
const waiting: string[] = [];
const listeners = new Set<() => void>();

export function sendFilesToPublish(paths: string[]) {
  waiting.push(...paths);
  listeners.forEach((listener) => listener());
}

export function onFilesForPublish(take: (paths: string[]) => void) {
  const run = () => {
    if (waiting.length) take(waiting.splice(0));
  };
  listeners.add(run);
  run();
  return () => {
    listeners.delete(run);
  };
}
