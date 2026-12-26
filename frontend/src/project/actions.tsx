import { useQuery } from "@tanstack/react-query";
import {
  Archive,
  ArchiveRestore,
  Copy,
  Download,
  EllipsisVertical,
  FileText,
  Pencil,
  Trash2,
  Upload,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api } from "@/api/client";
import { q, touched, useAction, useProjectChanged } from "@/api/queries";
import type { DuplicateIn, MemberOut, ProjectOut, ProjectRole } from "@/api/schema";
import { today } from "@/lib/dates";
import { download } from "@/lib/download";

import { PROJECT_ROLE } from "@/lib/labels";
import { useMe } from "@/session";
import { Button, IconButton } from "@/ui/button";
import { confirm, Dialog } from "@/ui/dialog";
import {
  CheckField,
  DateField,
  Form,
  FormDialog,
  inputClass,
  options,
  SelectField,
  TextField,
} from "@/ui/form";
import { Menu, MenuDivider, MenuItem } from "@/ui/menu";
import { Bones, Loaded } from "@/ui/page";
import { Avatar } from "@/ui/status";
import { checkDates, ProjectFields, projectBody } from "./fields";
import { ImportDialog } from "./import";
import { useIsOwner } from "./use";

type Open = "edit" | "duplicate" | "members" | "import" | null;

/** Lo que se hace con el proyecto entero, y no con algo de dentro. */
export function ProjectMenu({ project }: { project: ProjectOut }) {
  const [open, setOpen] = useState<Open>(null);
  const me = useMe();
  const isOwner = useIsOwner(project.id);
  const navigate = useNavigate();
  const path = { project_id: project.id };
  const touches = touched("project", project.id);
  const archive = useAction(() => api.post("/projects/{project_id}/archive", { path }), {
    done: "Proyecto archivado",
    touches,
  });
  const restore = useAction(() => api.post("/projects/{project_id}/restore", { path }), {
    done: "Proyecto recuperado",
    touches,
  });
  const remove = useAction(() => api.delete("/projects/{project_id}", { path }), {
    done: "Proyecto borrado",
    onDone: () => navigate("/"),
    touches: [["portfolio"], ["projects"]],
  });
  const save = useAction(() => download("/projects/{project_id}/export", { path }, `${project.code}.xlsx`));
  const close = () => setOpen(null);

  return (
    <>
      <Menu
        align="end"
        trigger={<IconButton icon={EllipsisVertical} label="Opciones del proyecto" variant="default" />}
      >
        {project.can_edit && (
          <MenuItem icon={Pencil} onSelect={() => setOpen("edit")}>
            Editar los datos
          </MenuItem>
        )}
        <MenuItem icon={Users} onSelect={() => setOpen("members")}>
          Quién tiene acceso
        </MenuItem>
        {me.can_write && (
          <MenuItem icon={Copy} onSelect={() => setOpen("duplicate")}>
            Duplicar
          </MenuItem>
        )}
        <MenuDivider />
        {me.can_write && (
          <MenuItem icon={FileText} to={`/reports?new=1&project=${project.id}`}>
            Crear un informe
          </MenuItem>
        )}
        {project.can_edit && (
          <MenuItem icon={Upload} onSelect={() => setOpen("import")}>
            Actualizar desde Excel
          </MenuItem>
        )}
        <MenuItem icon={Download} onSelect={() => save.mutate()}>
          Descargar en Excel
        </MenuItem>
        {isOwner && <MenuDivider />}
        {isOwner && !project.is_archived && (
          <MenuItem
            icon={Archive}
            onSelect={async () => {
              const isSure = await confirm({
                title: `¿Archivar «${project.name}»?`,
                text: "Deja de contar en la cartera y en los avisos. Se puede recuperar cuando quieras.",
                action: "Archivar",
                isSafe: true,
              });
              if (isSure) archive.mutate();
            }}
          >
            Archivar
          </MenuItem>
        )}
        {isOwner && project.is_archived && (
          <>
            <MenuItem icon={ArchiveRestore} onSelect={() => restore.mutate()}>
              Recuperar
            </MenuItem>
            <MenuItem
              danger
              icon={Trash2}
              onSelect={async () => {
                const isSure = await confirm({
                  title: `¿Borrar «${project.name}» para siempre?`,
                  text: "Se borran su plan, su registro, sus documentos y su historia. No se puede deshacer.",
                  action: "Borrar",
                });
                if (isSure) remove.mutate();
              }}
            >
              Borrar
            </MenuItem>
          </>
        )}
      </Menu>
      {open === "edit" && <EditProject project={project} onClose={close} />}
      {open === "duplicate" && <DuplicateProject project={project} onClose={close} />}
      {open === "members" && <Members project={project} canManage={isOwner} onClose={close} />}
      {open === "import" && <ImportDialog project_id={project.id} onClose={close} />}
    </>
  );
}

export function EditProject({ project, onClose }: { project: ProjectOut; onClose: () => void }) {
  const changed = useProjectChanged(project.id);
  return (
    <FormDialog
      title="Datos del proyecto"
      width="42rem"
      submit="Guardar"
      onClose={onClose}
      check={checkDates}
      onSubmit={async (values) => {
        await api.patch("/projects/{project_id}", {
          path: { project_id: project.id },
          body: { ...projectBody(values), tracks_register: values.flag("tracks_register") },
        });
        await changed();
      }}
    >
      <ProjectFields project={project} />
      <CheckField
        name="tracks_register"
        label="Se llevan incidencias, cambios y decisiones"
        hint="Si no se registran, la calidad, el alcance y el cliente salen «sin datos» en vez de «en buen estado»."
        defaultChecked={project.tracks_register}
      />
    </FormDialog>
  );
}

const PARTS: Record<NonNullable<DuplicateIn["include"]>[number], string> = {
  team: "El equipo y su dedicación",
  risks: "Los riesgos, abiertos de nuevo",
  budget: "El presupuesto, sin lo gastado",
};

function DuplicateProject({ project, onClose }: { project: ProjectOut; onClose: () => void }) {
  const navigate = useNavigate();
  const create = useAction(
    (body: DuplicateIn) =>
      api.post("/projects/{project_id}/duplicate", { path: { project_id: project.id }, body }),
    { touches: [["portfolio"], ["projects"]] },
  );
  return (
    <FormDialog
      title={`Duplicar «${project.name}»`}
      description="Copia el plan con todas sus tareas pendientes y las mismas duraciones."
      submit="Duplicar"
      onClose={onClose}
      onSubmit={async (values) => {
        const copy = await create.mutateAsync({
          name: values.required("name"),
          code: values.text("code")?.toUpperCase() ?? null,
          start_date: values.required("start_date"),
          include: values.all("include") as NonNullable<DuplicateIn["include"]>,
        });
        void navigate(`/projects/${copy.id}`);
      }}
    >
      <TextField
        name="name"
        label="Nombre"
        required
        maxLength={160}
        defaultValue={`${project.name.slice(0, 152)} (copia)`}
        onFocus={(event) => event.currentTarget.select()}
        missing="Escribe el nombre del proyecto."
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <DateField name="start_date" label="Empieza" required defaultValue={today()} />
        <TextField
          name="code"
          label="Código"
          maxLength={12}
          autoCapitalize="characters"
          spellCheck={false}
          hint="Si lo dejas vacío se saca del nombre."
        />
      </div>
      <fieldset className="grid gap-2">
        <legend className="mb-2 font-[560]">Copiar también</legend>
        {Object.entries(PARTS).map(([key, label]) => (
          <CheckField key={key} name="include" value={key} label={label} defaultChecked={key === "team"} />
        ))}
      </fieldset>
    </FormDialog>
  );
}

const ROLE_HELP = "Quien es responsable puede además dar acceso, archivar y borrar el proyecto.";

function Members({
  project,
  canManage,
  onClose,
}: {
  project: ProjectOut;
  canManage: boolean;
  onClose: () => void;
}) {
  const members = useQuery(q.members(project.id));
  const people = useQuery(q.people());
  const touches = [["project", project.id, "members"], ["portfolio"]];
  const path = (user_id: string) => ({ project_id: project.id, user_id });
  const set = useAction(
    ({ user_id, role }: { user_id: string; role: ProjectRole }) =>
      api.put("/projects/{project_id}/members/{user_id}", { path: path(user_id), body: { role } }),
    { touches },
  );
  const remove = useAction(
    (user_id: string) => api.delete("/projects/{project_id}/members/{user_id}", { path: path(user_id) }),
    { touches, done: "Acceso retirado" },
  );
  const inside = new Set(members.data?.map((member) => member.user_id));
  const others = (people.data ?? []).filter((person) => !inside.has(person.id));
  const isLastOwner = (member: MemberOut) =>
    member.role === "OWNER" && members.data?.filter((item) => item.role === "OWNER").length === 1;

  return (
    <Dialog title="Quién tiene acceso" description={canManage ? ROLE_HELP : undefined} onClose={onClose}>
      <Loaded query={members} bones={<Bones rows={3} />}>
        {(rows) => (
          <ul className="grid gap-1">
            {rows.map((member) => (
              <li key={member.user_id} className="flex min-h-row items-center gap-3">
                <Avatar name={member.name} size={30} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{member.name}</span>
                  <span className="block truncate text-ink-2 text-sm">{member.email}</span>
                </span>
                {canManage && !isLastOwner(member) ? (
                  <>
                    <select
                      aria-label={`Permiso de ${member.name}`}
                      className={`${inputClass} w-36!`}
                      value={member.role}
                      onChange={(event) =>
                        set.mutate({ user_id: member.user_id, role: event.target.value as ProjectRole })
                      }
                    >
                      {options(PROJECT_ROLE).map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                    <IconButton
                      icon={X}
                      label={`Quitar el acceso a ${member.name}`}
                      onClick={() => remove.mutate(member.user_id)}
                    />
                  </>
                ) : (
                  <span className="text-ink-2">{PROJECT_ROLE[member.role]}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </Loaded>
      <p className="mt-3 text-ink-2 text-sm">
        Las personas de administración ven todos los proyectos aunque no salgan aquí.
      </p>
      {canManage && others.length > 0 && (
        <Form
          key={inside.size}
          className="mt-5 grid grid-cols-[1fr_auto_auto] items-end gap-2 border-line border-t pt-5 max-sm:grid-cols-1"
          onSubmit={(values) =>
            set.mutateAsync({
              user_id: values.required("person"),
              role: values.choice<ProjectRole>("role") ?? "EDITOR",
            })
          }
        >
          <SelectField
            name="person"
            label="Dar acceso a"
            required
            empty="Elige a alguien"
            missing="Elige a quién dar acceso."
            options={others.map((person) => ({ value: person.id, label: person.name }))}
          />
          <SelectField name="role" label="Permiso" defaultValue="EDITOR" options={options(PROJECT_ROLE)} />
          <Button type="submit" icon={UserPlus} busy={set.isPending}>
            Añadir
          </Button>
        </Form>
      )}
    </Dialog>
  );
}

/** Aviso de que se está viendo un proyecto archivado, con la forma de recuperarlo. */
export function ArchivedNote({ project }: { project: ProjectOut }) {
  const isOwner = useIsOwner(project.id);
  const restore = useAction(
    () => api.post("/projects/{project_id}/restore", { path: { project_id: project.id } }),
    { done: "Proyecto recuperado", touches: touched("project", project.id) },
  );
  return (
    <p className="mb-5 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md bg-sunken px-4 py-2.5">
      <Archive size={16} strokeWidth={1.75} aria-hidden="true" />
      <span className="me-auto">Está archivado: no cuenta en la cartera ni genera avisos.</span>
      {isOwner && (
        <Button size="sm" busy={restore.isPending} onClick={() => restore.mutate()}>
          Recuperar
        </Button>
      )}
    </p>
  );
}
