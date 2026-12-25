import { useSearchParams } from "react-router";

/**
 * Un filtro que vive en la dirección: se comparte con un enlace y «Atrás» no lo pierde.
 * No añade entradas al historial: afinar un filtro no es ir a otro sitio.
 */
export function useParam(name: string): [value: string, set: (value: string | null) => void] {
  const [params, setParams] = useSearchParams();
  return [
    params.get(name) ?? "",
    (value) =>
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          if (value) next.set(name, value);
          else next.delete(name);
          return next;
        },
        { replace: true, preventScrollReset: true },
      ),
  ];
}
