import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { makeProject } from "@/__tests__/fixtures";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const createMutateAsync = vi.fn();
const updateMutate = vi.fn();
const deleteMutate = vi.fn();
vi.mock("@/lib/queries", () => ({
  useCreateProject: () => ({ mutateAsync: createMutateAsync }),
  useUpdateProject: () => ({ mutate: updateMutate, isPending: false }),
  useDeleteProject: () => ({ mutate: deleteMutate, isPending: false }),
}));

// Imported after mocks are registered.
const { NewProjectForm } = await import("@/app/(app)/projects/new/new-project-form");
const { ProjectActions } = await import("@/components/research/project-actions");

beforeEach(() => vi.clearAllMocks());

describe("NewProjectForm", () => {
  it("blocks submission and explains invalid input", async () => {
    const user = userEvent.setup();
    render(<NewProjectForm />);
    await user.click(screen.getByRole("button", { name: "Create project" }));
    expect(await screen.findByText(/Describe the question in at least 10 characters/)).toBeInTheDocument();
    expect(screen.getByText(/Use at least 3 characters/)).toBeInTheDocument();
    expect(createMutateAsync).not.toHaveBeenCalled();
  });

  it("submits trimmed values with the chosen research type", async () => {
    const user = userEvent.setup();
    createMutateAsync.mockImplementation(async (_input, opts) => {
      const project = makeProject({ id: "new-id" });
      opts?.onSuccess?.(project);
      return project;
    });
    render(<NewProjectForm />);
    await user.type(screen.getByLabelText("Research question"), "  Does hybrid retrieval help RAG?  ");
    await user.type(screen.getByLabelText("Project title"), "Hybrid RAG");
    await user.click(screen.getByRole("radio", { name: /Literature-only research/ }));
    await user.click(screen.getByRole("button", { name: "Create project" }));

    await waitFor(() => expect(createMutateAsync).toHaveBeenCalledTimes(1));
    expect(createMutateAsync.mock.calls[0][0]).toEqual({
      title: "Hybrid RAG",
      research_question: "Does hybrid retrieval help RAG?",
      description: undefined,
      domain: "general",
    });
    expect(push).toHaveBeenCalledWith("/projects/new-id");
  });
});

describe("ProjectActions", () => {
  it("archives through the API", async () => {
    const user = userEvent.setup();
    render(<ProjectActions project={makeProject()} />);
    await user.click(screen.getByRole("button", { name: /Actions for/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Archive" }));
    expect(updateMutate).toHaveBeenCalledWith({ status: "archived" }, expect.anything());
  });

  it("offers restore for archived projects", async () => {
    const user = userEvent.setup();
    render(<ProjectActions project={makeProject({ status: "archived" })} />);
    await user.click(screen.getByRole("button", { name: /Actions for/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Restore" }));
    expect(updateMutate).toHaveBeenCalledWith({ status: "draft" }, expect.anything());
  });

  it("requires explicit confirmation before deleting", async () => {
    const user = userEvent.setup();
    render(<ProjectActions project={makeProject({ id: "p-9" })} />);
    await user.click(screen.getByRole("button", { name: /Actions for/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete…" }));
    expect(deleteMutate).not.toHaveBeenCalled();

    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("cannot be undone");
    await user.click(screen.getByRole("button", { name: "Delete permanently" }));
    expect(deleteMutate).toHaveBeenCalledWith("p-9", expect.anything());
  });

  it("can cancel deletion", async () => {
    const user = userEvent.setup();
    render(<ProjectActions project={makeProject()} />);
    await user.click(screen.getByRole("button", { name: /Actions for/ }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete…" }));
    await user.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(deleteMutate).not.toHaveBeenCalled();
  });
});
