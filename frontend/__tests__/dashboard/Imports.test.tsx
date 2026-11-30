import ImportsPage from "@/app/(dashboard)/workspace/imports/page";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const { getAllProjects, getAllJobs, createJob, apiClient } = vi.hoisted(() => ({
    apiClient: vi.fn(),
    getAllProjects: vi.fn(),
    getAllJobs: vi.fn(),
    createJob: vi.fn(),
}));

vi.mock("@/context/AuthContext", () => ({
    useAuth: () => ({
        user: { userId: "user-1", access_token: "auth-token" },
    }),
}));
vi.mock("@/lib/api/utils", () => ({apiClient}));
vi.mock("@/lib/api/api", () => ({
    getAllProjects, getAllJobs, createJob,
}));
vi.mock("@/components/FilesPanel", () => ({
    default: ({ projectId }: { projectId: string }) => <div data-testid="import-file-panel">{projectId}</div>,
}));

describe("Workspace Imports", () => {
    beforeEach(() => {
        apiClient.mockReset().mockResolvedValue({ok:true,data:{scanner_prerequisites_detected:false,private_scanner_self_test_verified:false,dwg_engine:"LIBREDWG",dwg_runtime_available:true,ocr_engine_detected:false,revit_native_conversion_available:false,revit_ifc_bridge_implemented:true,customer_upload_verified:false}});
        getAllProjects.mockReset().mockResolvedValue({
            ok: true, data: [{ id: "project-1", input_text: "Residential plan" }],
        });
        getAllJobs.mockReset().mockResolvedValue({
            ok: true, data: [{ id: "job-1", status: "queued" }],
        });
        createJob.mockReset().mockResolvedValue({
            ok: true, data: { id: "job-2", status: "queued" },
        });
    });

    it("lists real projects and exposes direct project upload", async () => {
        render(<ImportsPage />);
        expect(await screen.findByRole("heading", { name: /CAD \/ BIM Imports/i })).toBeInTheDocument();
        await waitFor(() => expect(screen.getByTestId("import-file-panel")).toHaveTextContent("project-1"));
        expect(screen.getByLabelText("Project for import")).toHaveValue("project-1");
        expect(getAllJobs).not.toHaveBeenCalled();
        expect(screen.queryByLabelText("Job for import")).not.toBeInTheDocument();
    });

    it("shows actual capability responses without pretending uploads are verified", async () => {
        render(<ImportsPage />);
        expect(await screen.findByText(/Scanner unavailable or signatures unverified/)).toBeVisible();
        expect(screen.getByText(/LIBREDWG · native runtime detected/)).toBeVisible();
        expect(screen.getByText(/Drawing OCR: engine unavailable/)).toBeVisible();
        expect(apiClient).toHaveBeenCalledWith("GET","/api/v1/files/capabilities",{userId:"user-1",access_token:"auth-token"});
    });

    it("does not select an arbitrary project or create a job before upload",async()=>{
        getAllProjects.mockResolvedValueOnce({ok:true,data:[{id:"project-1",title:"Residence"},{id:"project-2",title:"Clinic"}]});
        render(<ImportsPage/>);
        expect(await screen.findByRole("option",{name:"Clinic"})).toBeInTheDocument();
        expect(screen.queryByTestId("import-file-panel")).not.toBeInTheDocument();
        fireEvent.change(screen.getByLabelText("Project for import"),{target:{value:"project-2"}});
        expect(await screen.findByTestId("import-file-panel")).toHaveTextContent("project-2");
        expect(createJob).not.toHaveBeenCalled();
    });

    it("shows API errors instead of rendering fake project data", async () => {
        getAllProjects.mockResolvedValueOnce({
            ok: false, data: null, error: { message: "Database unavailable" },
        });
        render(<ImportsPage />);
        expect(await screen.findByRole("alert")).toHaveTextContent("Database unavailable");
        expect(screen.queryByTestId("import-file-panel")).not.toBeInTheDocument();
    });
});
