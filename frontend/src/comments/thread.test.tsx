import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { serve, show } from "@/testing/app";
import { Comments } from "./thread";

const PEOPLE = [
  { id: "1", name: "Marcos Iturbe" },
  { id: "2", name: "Ada Gil" },
];

describe("mencionar a alguien", () => {
  it("lo que se teclea justo después va detrás del nombre, aunque la pantalla vaya lenta", async () => {
    const calls = serve({
      "GET /comments": [200, { comments: [], people: PEOPLE }],
      "POST /comments": [201, {}],
    });
    // Un equipo ahogado: ningún fotograma llega a pintarse mientras se escribe.
    const later: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (run: FrameRequestCallback) => later.push(run));
    const user = userEvent.setup();
    show(<Comments place={{ project_id: "p", target: "project" }} />);
    const box = (await screen.findByLabelText("Escribir un comentario")) as HTMLTextAreaElement;
    // En medio de la frase, que es donde el cursor no puede acabar al final.
    await user.type(box, "Lo mira y me dice");
    box.setSelectionRange(8, 8);
    fireEvent.select(box);
    await user.keyboard("@mar");
    await user.keyboard("{Enter}");
    expect(box.value).toBe("Lo mira @Marcos Iturbe y me dice");
    await user.keyboard("hoy ");
    for (const run of later) run(0);
    await user.keyboard("mismo ");
    expect(box.value).toBe("Lo mira @Marcos Iturbe hoy mismo y me dice");
    await user.keyboard("{Control>}{Enter}{/Control}");
    await waitFor(() =>
      expect(calls.find((call) => call.route === "POST /comments")?.body).toEqual({
        project_id: "p",
        target: "project",
        text: "Lo mira @Marcos Iturbe hoy mismo y me dice",
      }),
    );
  });
});
