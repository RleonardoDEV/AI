import { LogOut, Search } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useLocation } from "react-router";
import { setTheme, useTheme } from "@/lib/theme";
import { useMe } from "@/session";
import { Button } from "@/ui/button";
import { Dialog } from "@/ui/dialog";
import { Segmented } from "@/ui/form";
import { FOLLOW, SETTINGS } from "./places";
import { signOut } from "./shell";
import { paletteOpen } from "./ui";

/** El resto de la aplicación, en el teléfono. */
export function More({ counts, onClose }: { counts: Record<string, number>; onClose: () => void }) {
  const me = useMe();
  const theme = useTheme();
  const { pathname } = useLocation();
  const opened = useRef(pathname);
  useEffect(() => {
    if (pathname !== opened.current) onClose();
  }, [pathname, onClose]);
  return (
    <Dialog title={me.name} description={me.workspace.name} onClose={onClose}>
      <Button
        icon={Search}
        className="w-full justify-start"
        onClick={() => {
          onClose();
          paletteOpen.set(true);
        }}
      >
        Buscar
      </Button>
      <ul className="mt-3 grid grid-cols-2 gap-1">
        {[...FOLLOW, SETTINGS].map(({ to, label, icon: Icon }) => (
          <li key={to}>
            <Link to={to} className="flex min-h-12 items-center gap-3 rounded-md px-3 hover:bg-hover">
              <Icon size={19} strokeWidth={1.75} aria-hidden="true" className="text-ink-2" />
              <span className="flex-1">{label}</span>
              {(counts[to] ?? 0) > 0 && <span className="tnum text-ink-2 text-sm">{counts[to]}</span>}
            </Link>
          </li>
        ))}
      </ul>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-line border-t pt-4">
        <Segmented
          label="Tema"
          value={theme}
          onChange={setTheme}
          options={[
            { value: "system", label: "Sistema" },
            { value: "light", label: "Claro" },
            { value: "dark", label: "Oscuro" },
          ]}
        />
        <Button icon={LogOut} variant="quiet" onClick={() => void signOut()}>
          Cerrar sesión
        </Button>
      </div>
    </Dialog>
  );
}
