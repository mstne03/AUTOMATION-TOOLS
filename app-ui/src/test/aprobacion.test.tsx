import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ApprovalCard } from "../chat/ApprovalCard";
import { approvalUpload } from "./fixtures";

describe("tarjeta de aprobación con clear_fields (SEO-53)", () => {
  it("dice qué se va a vaciar y no interpreta HTML", () => {
    const args = { video_id: "v1", clear_fields: ["description", "tags", "<img src=x>"] };
    const { container } = render(
      <ApprovalCard approval={{ ...approvalUpload, tool: "youtube_update_video", args }} onResolver={async () => {}} />,
    );
    expect(screen.getByRole("rowheader", { name: "Se vaciará" })).toBeTruthy();
    expect(screen.getByTestId("approval-vaciar").textContent).toBe(
      "Descripción, Etiquetas, <img src=x> (se borra el contenido actual)",
    );
    expect(container.querySelector("img")).toBeNull();
  });
});
