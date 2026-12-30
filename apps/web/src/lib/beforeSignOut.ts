type Task = () => Promise<unknown> | undefined;

const LIMIT_MS = 3000;
const tasks = new Set<Task>();

export function onBeforeSignOut(task: Task): () => void {
  tasks.add(task);
  return () => void tasks.delete(task);
}

export async function runBeforeSignOut(): Promise<void> {
  if (tasks.size === 0) return;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const limit = new Promise((resolve) => (timer = setTimeout(resolve, LIMIT_MS)));
  await Promise.race([Promise.allSettled([...tasks].map((task) => task())), limit]);
  clearTimeout(timer);
}
