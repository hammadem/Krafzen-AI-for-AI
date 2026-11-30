import DrawingLayerViewer from "@/components/cad/DrawingLayerViewer";
import {render,screen,fireEvent,within} from "@testing-library/react";

const {catalog}=vi.hoisted(()=>({catalog:vi.fn()}));
vi.mock("@/context/AuthContext",()=>({useAuth:()=>({user:{userId:"owner",access_token:"token"}})}));
vi.mock("@/lib/api/api",()=>({getProjectFiles:catalog}));
vi.mock("@/lib/api/utils",()=>({getApiBaseUrl:()=>"https://api.example"}));

describe("Native drawing viewer",()=>{
    beforeEach(()=>{
        catalog.mockResolvedValue({ok:true,data:[{id:"drawing",name:"Office.dxf",version:1,file_type:"dxf"}]});
        vi.stubGlobal("fetch",vi.fn().mockResolvedValue({
            ok:true,json:async()=>({file_id:"drawing",version:1,source_sha256:"hash",insunits:6,entity_count:3,
                bounds:[0,0,6,6],limitations:"Dimensions counted but omitted.",
                layers:[
                    {name:"WALLS",counts:{LINE:1},visible_count:1,omitted_count:0,shapes:[{kind:"poly",points:[[0,0],[5,0]],closed:false}]},
                    {name:"DOORS",counts:{ARC:1},visible_count:1,omitted_count:0,shapes:[{kind:"poly",points:[[1,0],[2,1]],closed:false}]},
                    {name:"DIMENSIONS",counts:{DIMENSION:1},visible_count:0,omitted_count:1,shapes:[]}
                ]})
        }));
    });
    afterEach(()=>vi.unstubAllGlobals());
    it("loads source geometry, hides selected layer and restores visibility",async()=>{
        render(<DrawingLayerViewer projectId="project" preferredFileId="drawing"/>);
        const svg=await screen.findByRole("img",{name:"Native CAD layer viewport"});
        expect(svg.querySelectorAll("polyline")).toHaveLength(2);
        expect(screen.getByText(/3 entities · 3 populated layers · Metres/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole("checkbox",{name:"WALLS"}));
        expect(svg.querySelectorAll("polyline")).toHaveLength(1);
        fireEvent.click(screen.getByRole("button",{name:"Hide all"}));
        expect(svg.querySelectorAll("polyline")).toHaveLength(0);
        fireEvent.click(screen.getByRole("button",{name:"Show all"}));
        expect(svg.querySelectorAll("polyline")).toHaveLength(2);
        expect(screen.getByRole("link",{name:"Export drawing"})).toHaveAttribute("href","/workspace/exports?project=project&file=drawing");
        expect(screen.getByText("Dimensions counted but omitted.")).toBeInTheDocument();
        expect(within(screen.getByLabelText("Native drawing inspection")).getByText("0 drawn · 1 omitted")).toBeInTheDocument();
    });
    it("does not draw another source on mismatched response",async()=>{
        vi.stubGlobal("fetch",vi.fn().mockResolvedValue({ok:true,json:async()=>({file_id:"wrong"})}));
        render(<DrawingLayerViewer projectId="project"/>);
        expect(await screen.findByRole("alert")).toHaveTextContent("Invalid source drawing response");
        expect(screen.queryByRole("img",{name:"Native CAD layer viewport"})).not.toBeInTheDocument();
    });
});
