import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, errorText } from "@/api/client";
import { q, refresh, touched } from "@/api/queries";
import type { ScheduleOut, TaskOut, TaskPatch } from "@/api/schema";
import { toast } from "@/ui/toast";

interface Change {
  id: string;
  patch: TaskPatch;
}

/** Lo que cambia en el cronograma a la espera de que el servidor lo recalcule entero. */
function inSchedule(schedule: ScheduleOut, key: string, patch: TaskPatch): ScheduleOut {
  const { planned_start, planned_end, title, owner, phase, status } = patch;
  const change = Object.fromEntries(
    Object.entries({ planned_start, planned_end, title, owner, phase, status }).filter(
      ([, value]) => value !== undefined,
    ),
  );
  return {
    ...schedule,
    tasks: schedule.tasks.map((task) => (task.key === key ? { ...task, ...change } : task)),
  };
}

/**
 * Guarda un cambio de una tarea. Se ve en el acto y, si el servidor lo rechaza, vuelve a como
 * estaba y se dice por qué.
 */
export function useTaskChange(project_id: string) {
  const client = useQueryClient();
  const tasksKey = q.tasks(project_id).queryKey;
  const scheduleKey = q.schedule(project_id).queryKey;
  return useMutation({
    mutationFn: ({ id, patch }: Change) =>
      api.patch("/projects/{project_id}/tasks/{task_id}", { path: { project_id, task_id: id }, body: patch }),
    onMutate: async ({ id, patch }) => {
      await Promise.all([
        client.cancelQueries({ queryKey: tasksKey }),
        client.cancelQueries({ queryKey: scheduleKey }),
      ]);
      const tasks = client.getQueryData(tasksKey);
      const schedule = client.getQueryData(scheduleKey);
      const key = tasks?.find((task) => task.id === id)?.key;
      client.setQueryData(tasksKey, (old) =>
        old?.map((task) => (task.id === id ? ({ ...task, ...patch } as TaskOut) : task)),
      );
      if (key) client.setQueryData(scheduleKey, (old) => old && inSchedule(old, key, patch));
      return { tasks, schedule };
    },
    onError: (error, _change, before) => {
      client.setQueryData(tasksKey, before?.tasks);
      client.setQueryData(scheduleKey, before?.schedule);
      toast(errorText(error), { isError: true });
    },
    onSuccess: (saved) =>
      client.setQueryData(tasksKey, (old) => old?.map((task) => (task.id === saved.id ? saved : task))),
    // Sin esperarlo: quien ha hecho el cambio ya sabe si se ha guardado.
    onSettled: () => void refresh(client, ...touched("project", project_id)),
  });
}
