import { useQuery } from "@tanstack/react-query";
import { q } from "@/api/queries";
import { useMe } from "@/session";
import { ButtonLink } from "@/ui/button";
import { Empty, Loaded } from "@/ui/page";
import { ShareList } from "../reports/share";

/** Todo lo que se puede leer desde fuera, junto, para poder cortarlo. */
export function Component() {
  const me = useMe();
  const shares = useQuery(q.shares());
  return (
    <div className="max-w-3xl">
      <Loaded query={shares}>
        {(items) =>
          items.length ? (
            <>
              <p className="mb-4 max-w-[70ch] text-pretty text-ink-2">
                {me.is_admin
                  ? "Los enlaces abiertos de todo el espacio."
                  : "Los enlaces que has creado y siguen abiertos."}{" "}
                Quien tenga uno puede leer ese informe sin cuenta.
              </p>
              {!me.workspace.allow_sharing && (
                <p className="mb-4 rounded-md bg-sunken p-3">
                  Ahora no se abren: los enlaces públicos están desactivados en este espacio.
                </p>
              )}
              <ShareList items={items} hasTitle />
            </>
          ) : (
            <Empty
              title="No hay nada compartido"
              action={<ButtonLink to="/reports">Ir a los informes</ButtonLink>}
            >
              Un informe se comparte desde su menú. El enlace es de solo lectura, caduca y aquí se puede
              borrar.
            </Empty>
          )
        }
      </Loaded>
    </div>
  );
}
