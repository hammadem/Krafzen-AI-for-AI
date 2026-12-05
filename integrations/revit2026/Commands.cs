using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using System.Security.Cryptography;
using System.Text.Json;
using Forms = System.Windows.Forms;

namespace Krafzen.RevitBridge;

internal static class Evidence
{
    internal static string Hash(string path)
    {
        using var input = File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(input)).ToLowerInvariant();
    }

    internal static string Folder()
    {
        using var dialog = new Forms.FolderBrowserDialog { Description = "Choose local output folder for KRAFZEN evidence" };
        if (dialog.ShowDialog() != Forms.DialogResult.OK) return "";
        var root = Path.GetFullPath(dialog.SelectedPath);
        if (!Directory.Exists(root) || new DriveInfo(Path.GetPathRoot(root)!).DriveType != DriveType.Fixed)
            throw new InvalidOperationException("Select a local fixed-drive folder.");
        var path = Path.Combine(root, "KRAFZEN-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(path);
        return path;
    }

    internal static void Manifest(string folder, object evidence)
    {
        var json = JsonSerializer.Serialize(evidence, new JsonSerializerOptions { WriteIndented = true });
        using var file = new FileStream(Path.Combine(folder,"manifest.json"), FileMode.CreateNew, FileAccess.Write);
        using var writer = new StreamWriter(file);
        writer.Write(json);
    }

    internal static void RequireFile(string path, string extension)
    {
        if (!File.Exists(path) || !string.Equals(Path.GetExtension(path), extension, StringComparison.OrdinalIgnoreCase)
            || new FileInfo(path).Length <= 0)
            throw new InvalidOperationException("Expected native output is absent or empty.");
    }

    internal static int Count(Document document) =>
        new FilteredElementCollector(document).WhereElementIsNotElementType().GetElementCount();

    internal static void FailureCleanup(string folder)
    {
        // Only an output folder created by this invocation is removed.
        if (!string.IsNullOrEmpty(folder) && Directory.Exists(folder))
            try { Directory.Delete(folder,true); } catch (IOException) { } catch (UnauthorizedAccessException) { }
    }
}

[Transaction(TransactionMode.Manual)]
public class ExportRevitSnapshot : IExternalCommand
{
    public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
    {
        string folder = "";
        try
        {
            var document = data.Application.ActiveUIDocument?.Document;
            if (document == null || document.IsFamilyDocument || document.IsWorkshared || document.IsModified
                || document.IsReadOnly || document.IsModifiable || string.IsNullOrEmpty(document.PathName)
                || !File.Exists(document.PathName) || !Path.GetExtension(document.PathName).Equals(".rvt",StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Open a saved, unmodified, non-workshared local RVT project. Cloud/workshared models are not supported.");
            if (new DriveInfo(Path.GetPathRoot(Path.GetFullPath(document.PathName))!).DriveType != DriveType.Fixed)
                throw new InvalidOperationException("Source RVT must be on a local fixed drive.");
            folder = Evidence.Folder();
            if (folder == "") return Result.Cancelled;
            var source = Path.Combine(folder,"source.rvt");
            var before = Evidence.Hash(document.PathName);
            File.Copy(document.PathName,source,false);
            if (Evidence.Hash(source) != before) throw new InvalidOperationException("Source changed during copy.");
            using (var tx = new Transaction(document,"KRAFZEN IFC snapshot"))
            {
                if (tx.Start() != TransactionStatus.Started) throw new InvalidOperationException("Unable to start IFC export transaction.");
                try
                {
                    using var options = new IFCExportOptions { FileVersion = IFCVersion.IFC4, ExportBaseQuantities = true };
                    if (!document.Export(folder,"model",options)) throw new InvalidOperationException("Revit reported IFC export failure.");
                }
                finally
                {
                    if (tx.GetStatus() == TransactionStatus.Started && tx.RollBack() != TransactionStatus.RolledBack)
                        throw new InvalidOperationException("IFC export transaction could not be rolled back.");
                }
            }
            var ifc = Path.Combine(folder,"model.ifc");
            Evidence.RequireFile(ifc,".ifc");
            if (Evidence.Hash(document.PathName) != before) throw new InvalidOperationException("Original RVT changed during export.");
            Evidence.Manifest(folder,new {
                format="krafzen-local-revit-bridge-v1", operation="native_revit_ifc_export",
                revit_version=data.Application.Application.VersionNumber,
                generated_utc=DateTimeOffset.UtcNow,
                source_rvt_sha256=before, output_ifc_sha256=Evidence.Hash(ifc),
                source_element_count=Evidence.Count(document), physical_accuracy_verified=false,
                independently_verified=false
            });
            TaskDialog.Show("KRAFZEN","Local RVT snapshot and Revit-exported IFC saved. Import source.rvt and model.ifc together through KRAFZEN's Revit bridge. Review manifest.json. No file was uploaded.");
            return Result.Succeeded;
        }
        catch (Exception ex) { Evidence.FailureCleanup(folder); message=ex.Message; return Result.Failed; }
    }
}

[Transaction(TransactionMode.Manual)]
public class CreateNativeRvtFromIfc : IExternalCommand
{
    public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
    {
        string folder="";
        Document? imported=null;
        Document? reopened=null;
        try
        {
            using var picker=new Forms.OpenFileDialog { Filter="IFC model (*.ifc)|*.ifc", CheckFileExists=true, Multiselect=false };
            if (picker.ShowDialog()!=Forms.DialogResult.OK) return Result.Cancelled;
            var source=Path.GetFullPath(picker.FileName);
            if (new DriveInfo(Path.GetPathRoot(source)!).DriveType!=DriveType.Fixed)
                throw new InvalidOperationException("IFC input must be local.");
            Evidence.RequireFile(source,".ifc");
            if (new FileInfo(source).Length>40L*1024*1024) throw new InvalidOperationException("IFC exceeds supported 40 MB limit.");
            folder=Evidence.Folder();
            if(folder=="")return Result.Cancelled;
            // Copy to a unique directory: the native importer receives exactly the
            // reviewed bytes; it cannot replace the user's original model.
            var copy=Path.Combine(folder,"source.ifc");
            var hash=Evidence.Hash(source);
            File.Copy(source,copy,false);
            if(Evidence.Hash(copy)!=hash)throw new InvalidOperationException("IFC changed while copying.");
            var app=data.Application.Application;
            imported=app.OpenIFCDocument(copy);
            if(imported==null || imported.IsFamilyDocument || imported.IsWorkshared || imported.IsModifiable)
                throw new InvalidOperationException("Revit did not create a supported standalone project.");
            var count=Evidence.Count(imported);
            if(count<=0)throw new InvalidOperationException("Imported project contains no elements.");
            var output=Path.Combine(folder,"model.rvt");
            using(var options=new SaveAsOptions { OverwriteExistingFile=false }) imported.SaveAs(output,options);
            imported.Close(false);imported=null;
            Evidence.RequireFile(output,".rvt");
            var nativeHash=Evidence.Hash(output);
            // Independently reopen native output with the genuine Revit engine.
            reopened=app.OpenDocumentFile(output);
            var reopenedCount=Evidence.Count(reopened);
            if(reopened.IsFamilyDocument || reopenedCount!=count)throw new InvalidOperationException("Native output reopen did not preserve element count.");
            reopened.Close(false);reopened=null;
            if(Evidence.Hash(output)!=nativeHash || Evidence.Hash(copy)!=hash)throw new InvalidOperationException("Evidence files changed.");
            Evidence.Manifest(folder,new {
                format="krafzen-local-revit-bridge-v1",operation="native_revit_ifc_to_rvt",
                revit_version=app.VersionNumber,generated_utc=DateTimeOffset.UtcNow,
                source_ifc_sha256=hash,output_rvt_sha256=nativeHash,
                imported_element_count=count,reopened_element_count=reopenedCount,
                native_reopen_completed=true,full_geometry_property_fidelity_verified=false,
                physical_accuracy_verified=false,independently_verified=false
            });
            TaskDialog.Show("KRAFZEN","Native RVT saved and reopened locally in Revit. Review model.rvt and manifest.json. IFC import may lose parametric properties; no geometry equivalence or approval is implied.");
            return Result.Succeeded;
        }
        catch(Exception ex)
        {
            try { reopened?.Close(false); } catch { }
            try { imported?.Close(false); } catch { }
            Evidence.FailureCleanup(folder);message=ex.Message;return Result.Failed;
        }
    }
}
