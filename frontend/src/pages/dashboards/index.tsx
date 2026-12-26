import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "@/api/client";
import { q, useAction } from "@/api/queries";
import type { DashboardIn, DashboardOut } from "@/api/schema";
import { ago, plural } from "@/lib/format";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { CheckField, FormDialog, RadioField, TextField } from "@/ui/form";
import { Empty, Loaded, PageHeader } from "@/ui/page";
import { type Column, DataTable } from "@/ui/table";

const COLUMNS: readonly Column<DashboardOut>[] = [
  {
    key: "name",
    label: "Panel",
    className: "wrap-anywhere min-w-44",
    sort: (item) => item.name,
    cell: (item) => (
      <>
        <Link to={`/dashboards/${item.id}`} className="row-link font-[560]">
          {item.name}
        </Link>
        {item.description && <span className="block text-ink-2 text-sm">{item.description}</span>}
      </>
    ),
  },
  {
    key: "count",
    label: "Gráficos",
    sort: (item) => item.widget_count,
    isNumber: true,
    from: "sm",
    cell: (item) => item.widget_count,
  },
  {
    key: "owner",
    label: "De",
    sort: (item) => item.owner,
    from: "md",
    cell: (item) => (item.is_mine ? "Tuyo" : item.owner),
  },
  {
    key: "shared",
    label: "Quién lo ve",
    from: "md",
    cell: (item) => (item.is_shared ? "Todo el espacio" : "Solo tú"),
  },
  {
    key: "updated",
    label: "Último cambio",
    sort: (item) => item.updated_at,
    from: "lg",
    isQuiet: true,
    cell: (item) => ago(item.updated_at),
  },
];

export function Component() {
  const me = useMe();
  const dashboards = useQuery(q.dashboards());
  const [adds, setAdds] = useState(false);
  return (
    <>
      <PageHeader
        title="Paneles"
        meta="Gráficos de uno o varios proyectos en una sola página, siempre con los datos de hoy."
        actions={
          me.can_write && (
            <Button variant="primary" icon={Plus} onClick={() => setAdds(true)}>
              Nuevo panel
            </Button>
          )
        }
      />
      <Loaded query={dashboards}>
        {(items) =>
          items.length ? (
            <DataTable
              label="Paneles"
              rows={items}
              columns={COLUMNS}
              rowKey={(item) => item.id}
              initial={{ key: "name", down: false }}
            />
          ) : (
            <Empty
              title="Todavía no hay ningún panel"
              action={me.can_write && <Button onClick={() => setAdds(true)}>Crear el primero</Button>}
            >
              Un panel reúne los gráficos que miras a menudo. Puedes partir de una plantilla o de una página
              en blanco.
            </Empty>
          )
        }
      </Loaded>
      {adds && <NewDashboard onClose={() => setAdds(false)} />}
    </>
  );
}

function NewDashboard({ onClose }: { onClose: () => void }) {
  const templates = useQuery(q.dashboardTemplates()).data ?? [];
  const navigate = useNavigate();
  const [chosen, setChosen] = useState("");
  const [name, setName] = useState<string | null>(null);
  const suggested = templates.find((template) => template.key === chosen)?.name ?? "";
  const create = useAction((body: DashboardIn) => api.post("/dashboards", { body }), {
    touches: [["dashboards"]],
    onDone: (made) => navigate(`/dashboards/${made.id}${chosen ? "" : "?edit=1"}`),
  });
  return (
    <FormDialog
      title="Nuevo panel"
      submit="Crear"
      onClose={onClose}
      onSubmit={(values) =>
        create.mutateAsync({
          name: values.required("name"),
          description: templates.find((template) => template.key === chosen)?.description ?? null,
          is_shared: values.flag("is_shared"),
          template: chosen || null,
        })
      }
    >
      <RadioField
        name="template"
        label="Empezar con"
        value={chosen}
        onChange={setChosen}
        options={[
          { value: "", label: "Una página en blanco", hint: "Añades los gráficos que quieras." },
          ...templates.map((template) => ({
            value: template.key,
            label: `${template.name} (${plural(template.widget_count, "gráfico")})`,
            hint: template.description,
          })),
        ]}
      />
      <TextField
        name="name"
        label="Nombre"
        required
        maxLength={120}
        value={name ?? suggested}
        onChange={(event) => setName(event.target.value)}
      />
      <CheckField
        name="is_shared"
        label="Compartir con el espacio"
        hint="Cada persona ve los datos de los proyectos a los que tiene acceso. Solo tú puedes cambiarlo."
      />
    </FormDialog>
  );
}
