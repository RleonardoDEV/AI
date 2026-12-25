import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { EllipsisVertical, NotebookPen, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, errorText } from "@/api/client";
import { q, touched, useAction, useProjectChanged } from "@/api/queries";
import type { DocumentOut, ProjectOut } from "@/api/schema";
import { daysBetween, today } from "@/lib/dates";
import { useDebounced } from "@/lib/debounce";
import { ago, daysText, fileSize, listed, nearDate, plural } from "@/lib/format";
import { highlight } from "@/lib/highlight";
import { useParam } from "@/lib/params";
import { fileBody } from "@/project/import";
import { MinutesDialog } from "@/project/minutes";
import { useProject } from "@/project/use";
import { IconButton } from "@/ui/button";
import { confirm } from "@/ui/dialog";
import { FileDrop } from "@/ui/file";
import { SearchBox } from "@/ui/form";
import { Spinner } from "@/ui/icons";
import { Menu, MenuItem } from "@/ui/menu";
import { Bones, Empty, Loaded } from "@/ui/page";
import { Tag } from "@/ui/status";
import { type Column, DataTable } from "@/ui/table";
import { toast } from "@/ui/toast";

const KINDS: Record<string, string> = {
  pdf: "PDF",
  docx: "Word",
  pptx: "PowerPoint",
  txt: "Texto",
  md: "Texto",
};
const ACCEPT = Object.keys(KINDS)
  .map((kind) => `.${kind}`)
  .join(",");

export function Component() {
  const project = useProject();
  const documents = useQuery(q.documents(project.id));
  const [text, setText] = useParam("q");
  const [reading, setReading] = useState<string | null>(null);
  return (
    <Loaded query={documents} bones={<Bones rows={6} />}>
      {(rows) => (
        <>
          <div className="grid gap-5">
            <p className="max-w-[75ch] text-ink-2">
              Actas, contratos y presentaciones del proyecto. El copiloto los lee para responder y cita la
              página de donde sale cada dato.
            </p>
            {project.can_edit && <Uploads project={project} />}
            {rows.length > 0 && (
              <SearchBox
                label="Buscar dentro de los documentos"
                value={text}
                onChange={setText}
                className="sm:max-w-96"
              />
            )}
          </div>
          {rows.length === 0 && !project.can_edit && (
            <Empty title="Este proyecto no tiene documentos" compact />
          )}
          {text.trim().length > 1 ? (
            <Passages project={project} text={text.trim()} />
          ) : (
            rows.length > 0 && <Files project={project} rows={rows} onRead={setReading} />
          )}
          {reading && (
            <MinutesDialog project={project} document_id={reading} onClose={() => setReading(null)} />
          )}
        </>
      )}
    </Loaded>
  );
}

/** Varios ficheros a la vez, uno detrás de otro: si uno falla, los demás entran igual. */
function Uploads({ project }: { project: ProjectOut }) {
  const changed = useProjectChanged(project.id);
  const [waiting, setWaiting] = useState<readonly string[]>([]);
  async function add(files: File[]) {
    setWaiting((names) => [...names, ...files.map((file) => file.name)]);
    const added: string[] = [];
    for (const file of files) {
      try {
        await api.post("/projects/{project_id}/documents", {
          path: { project_id: project.id },
          body: fileBody(file),
        });
        added.push(file.name);
      } catch (error) {
        toast(`${file.name}: ${errorText(error)}`, { isError: true });
      }
      setWaiting((names) => {
        const at = names.indexOf(file.name);
        return names.filter((_, index) => index !== at);
      });
    }
    if (!added.length) return;
    toast(added.length === 1 ? `«${added[0]}» añadido` : `${added.length} documentos añadidos`);
    await changed();
  }
  return (
    <div>
      <FileDrop
        label="Añadir documentos"
        hint="PDF, Word, PowerPoint o texto, hasta 10 MB. Se guarda el texto, no el fichero."
        accept={ACCEPT}
        multiple
        compact
        onFiles={(files) => void add(files)}
      />
      <p role="status" className="mt-2 flex items-center gap-2 text-ink-2 empty:hidden">
        {waiting.length > 0 && (
          <>
            <Spinner /> Leyendo {listed(waiting)}
          </>
        )}
      </p>
    </div>
  );
}

function Files({
  project,
  rows,
  onRead,
}: {
  project: ProjectOut;
  rows: readonly DocumentOut[];
  onRead: (id: string) => void;
}) {
  const now = today();
  const remove = useAction(
    (document: DocumentOut) =>
      api.delete("/projects/{project_id}/documents/{document_id}", {
        path: { project_id: project.id, document_id: document.id },
      }),
    { done: "Documento borrado", touches: touched("project", project.id) },
  );
  const columns: Column<DocumentOut>[] = [
    {
      key: "name",
      label: "Documento",
      className: "min-w-48",
      sort: (row) => row.name,
      cell: (row) => (
        <>
          <span className="break-words">{row.name}</span>
          {row.injection_flag && (
            <span className="mt-1 block">
              <Tag tone="warning">Contiene instrucciones dirigidas a una IA</Tag>
              <span className="mt-0.5 block max-w-[52ch] text-ink-2 text-sm">
                El copiloto no las sigue: trata el texto como dato y le da menos peso.
              </span>
            </span>
          )}
        </>
      ),
    },
    {
      key: "kind",
      label: "Tipo",
      from: "md",
      sort: (row) => KINDS[row.kind] ?? row.kind,
      cell: (row) => KINDS[row.kind] ?? row.kind.toUpperCase(),
    },
    {
      key: "size",
      label: "Tamaño",
      isNumber: true,
      from: "lg",
      sort: (row) => row.size_bytes,
      cell: (row) => fileSize(row.size_bytes),
    },
    {
      key: "added",
      label: "Añadido",
      from: "sm",
      sort: (row) => row.created_at,
      cell: (row) => (
        <>
          {ago(row.created_at)}
          {row.uploaded_by && <span className="text-ink-2"> por {row.uploaded_by}</span>}
        </>
      ),
    },
    {
      key: "expires",
      label: "Se borra el",
      from: "md",
      sort: (row) => row.expires_on,
      cell: (row) => nearDate(row.expires_on, now),
    },
    {
      key: "menu",
      label: "Opciones",
      isQuiet: true,
      className: "w-12 text-end",
      cell: (row) =>
        project.can_edit && (
          <Menu
            align="end"
            trigger={<IconButton icon={EllipsisVertical} label={`Opciones de ${row.name}`} hint="Opciones" />}
          >
            <MenuItem icon={NotebookPen} onSelect={() => onRead(row.id)}>
              Pasar al plan
            </MenuItem>
            <MenuItem
              icon={Trash2}
              danger
              onSelect={async () => {
                const isSure = await confirm({
                  title: `¿Borrar «${row.name}»?`,
                  text: "El copiloto dejará de encontrarlo. Las respuestas que ya lo citan no cambian.",
                  action: "Borrar",
                });
                if (isSure) remove.mutate(row);
              }}
            >
              Borrar
            </MenuItem>
          </Menu>
        ),
    },
  ];
  return (
    <div className="mt-6">
      <DataTable
        label="Documentos del proyecto"
        rows={rows}
        columns={columns}
        rowKey={(row) => row.id}
        initial={{ key: "added", down: true }}
      />
      <p className="mt-3 text-ink-2 text-sm">
        {plural(rows.length, "documento", "documentos")}. El texto se borra solo a los {keptFor(rows)} de
        añadirlo.
      </p>
    </div>
  );
}

/** El plazo lo decide quien instala la aplicación: se deduce de las fechas, no se escribe aquí. */
const keptFor = ([first]: readonly DocumentOut[]) =>
  first ? daysText(daysBetween(first.created_at.slice(0, 10), first.expires_on)) : "";

function Passages({ project, text }: { project: ProjectOut; text: string }) {
  const query = useDebounced(text, 250);
  const found = useQuery({
    queryKey: ["project", project.id, "documents", "search", query],
    queryFn: ({ signal }) =>
      api.get("/documents/search", { query: { q: query, project_id: project.id }, signal }),
    placeholderData: keepPreviousData,
  });
  return (
    <Loaded query={found} bones={<Bones rows={4} className="mt-6" />}>
      {(hits) =>
        hits.length === 0 ? (
          <Empty title={`Nada sobre «${query}» en los documentos`} compact>
            Prueba con otra palabra, o pregúntaselo al copiloto.
          </Empty>
        ) : (
          <ol className="mt-6 border-line border-t" aria-busy={found.isPlaceholderData}>
            {hits.map((hit) => (
              <li
                key={`${hit.document}${hit.locator}${hit.excerpt.slice(0, 40)}`}
                className="border-line border-b py-4"
              >
                <p className="text-ink-2 text-sm">
                  {hit.document} · {hit.locator}
                </p>
                <blockquote className="mt-1 max-w-[75ch] whitespace-pre-line text-pretty">
                  {highlight(hit.excerpt, query).map((piece, index) =>
                    piece.isHit ? (
                      // biome-ignore lint/suspicious/noArrayIndexKey: los trozos no cambian de sitio
                      <mark key={index}>{piece.text}</mark>
                    ) : (
                      piece.text
                    ),
                  )}
                </blockquote>
                {hit.is_suspicious && (
                  <Tag tone="warning">Contiene instrucciones dirigidas a una IA: no se siguen</Tag>
                )}
              </li>
            ))}
          </ol>
        )
      }
    </Loaded>
  );
}
