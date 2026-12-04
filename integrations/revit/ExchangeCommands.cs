using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using WinForms = System.Windows.Forms;

namespace Krafzen.RevitBridge;

internal static class Exchange
{
    internal const long PlatformLimit = 40L * 1024 * 1024;
    internal static string Hash(string file)
    {
        using var stream = File.OpenRead(file);
        return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }
    internal static void RequireFile(string path, string extension, long? limit)
    {
        var f = new FileInfo(path);
        if (!f.Exists || !f.Extension.Equals(extension, StringComparison.OrdinalIgnoreCase)
            || f.Length <= 0 || (limit.HasValue && f.Length > limit.Value))
            throw new InvalidOperationException("Missing, invalid or oversized " + extension + " file.");
    }
    internal static void RequireIfc(string path)
    {
        RequireFile(path, ".ifc", PlatformLimit);
        using var stream = File.OpenRead(path);
        using var reader = new StreamReader(stream, Encoding.UTF8, true);
        if (!(reader.ReadLine() ?? "").Trim().Equals("ISO-10303-21;", StringComparison.Ordinal))
            throw new InvalidOperationException("Export did not produce an IFC STEP document.");
        stream.Seek(Math.Max(0, stream.Length - 512), SeekOrigin.Begin);
        reader.DiscardBufferedData();
        if (!reader.ReadToEnd().Contains("END-ISO-10303-21;", StringComparison.Ordinal))
            throw new InvalidOperationException("IFC STEP terminator missing.");
    }
    internal static string? ChooseFolder()
    {
        using var dialog = new WinForms.FolderBrowserDialog { Description = "Select a local KRAFZEN exchange folder", UseDescriptionForTitle = true };
        return dialog.ShowDialog() == WinForms.DialogResult.OK ? dialog.SelectedPath : null;
    }
    internal static string NewFolder(string root)
    {
        var path = Path.Combine(root, "Krafzen-exchange-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(path);
        return path;
    }
    internal static void WriteManifest(string folder, string direction, string source, string result, string version)
    {
        var data = new {
            method = "autodesk_revit_desktop_api_exchange_v1",
            direction, revit_version = version, utc = DateTimeOffset.UtcNow,
            source_file = Path.GetFileName(source), source_sha256 = Hash(source),
            result_file = Path.GetFileName(result), result_sha256 = Hash(result),
            engineering_accuracy_verified = false, requires_professional_review = true,
            limitations = "Native desktop API exchange; semantic equivalence, families, parameters and construction suitability not verified."
        };
        using var output = new FileStream(Path.Combine(folder, "exchange.json"), FileMode.CreateNew);
        JsonSerializer.Serialize(output, data, new JsonSerializerOptions { WriteIndented = true });
    }
}

[Transaction(TransactionMode.Manual)]
public sealed class ExportToKrafzen : IExternalCommand
{
    public Result Execute(ExternalCommandData commandData, ref string message, ElementSet elements)
    {
        try
        {
            var ui = commandData.Application;
            var doc = ui.ActiveUIDocument?.Document;
            if (doc is null || doc.IsFamilyDocument || doc.IsLinked || doc.IsWorkshared || doc.IsModified ||
                string.IsNullOrWhiteSpace(doc.PathName) || !File.Exists(doc.PathName))
                throw new InvalidOperationException("Open a saved, unchanged, local, non-workshared Revit project. Save changes before export.");
            Exchange.RequireFile(doc.PathName, ".rvt", Exchange.PlatformLimit);
            var root = Exchange.ChooseFolder();
            if (root is null) return Result.Cancelled;
            var folder = Exchange.NewFolder(root);
            var source = Path.Combine(folder, "source.rvt");
            var target = Path.Combine(folder, "model.ifc");
            var before = Exchange.Hash(doc.PathName);
            File.Copy(doc.PathName, source, false);
            if (before != Exchange.Hash(source)) throw new InvalidOperationException("Source changed during copy.");
            using (var tx = new Transaction(doc, "KRAFZEN IFC export"))
            {
                if (tx.Start() != TransactionStatus.Started) throw new InvalidOperationException("Could not start native IFC export.");
                try
                {
                    using var options = new IFCExportOptions { FileVersion = IFCVersion.IFC4, ExportBaseQuantities = true };
                    if (!doc.Export(folder, "model.ifc", options)) throw new InvalidOperationException("Revit IFC export failed.");
                }
                finally
                {
                    if (tx.GetStatus() == TransactionStatus.Started && tx.RollBack() != TransactionStatus.RolledBack)
                        throw new InvalidOperationException("Export transaction did not roll back; review the document.");
                }
            }
            Exchange.RequireIfc(target);
            if (Exchange.Hash(doc.PathName) != before || Exchange.Hash(source) != before)
                throw new InvalidOperationException("Original saved source changed; exchange is not valid.");
            Exchange.WriteManifest(folder, "RVT_to_IFC", source, target, ui.Application.VersionNumber);
            TaskDialog.Show("KRAFZEN", "Native IFC exchange saved locally. Review it, then upload source.rvt and model.ifc using the existing Revit desktop bridge in KRAFZEN Imports.\n" + folder);
            return Result.Succeeded;
        }
        catch (Exception ex) { message = ex.Message; return Result.Failed; }
    }
}

[Transaction(TransactionMode.Manual)]
public sealed class ImportFromKrafzen : IExternalCommand
{
    public Result Execute(ExternalCommandData commandData, ref string message, ElementSet elements)
    {
        Document? imported = null;
        try
        {
            using var select = new WinForms.OpenFileDialog { Filter = "IFC STEP (*.ifc)|*.ifc", CheckFileExists = true, Multiselect = false, Title = "Select a reviewed KRAFZEN IFC model" };
            if (select.ShowDialog() != WinForms.DialogResult.OK) return Result.Cancelled;
            Exchange.RequireIfc(select.FileName);
            var root = Exchange.ChooseFolder();
            if (root is null) return Result.Cancelled;
            var folder = Exchange.NewFolder(root);
            var source = Path.Combine(folder, "source.ifc");
            var target = Path.Combine(folder, "converted.rvt");
            var before = Exchange.Hash(select.FileName);
            File.Copy(select.FileName, source, false);
            if (before != Exchange.Hash(source)) throw new InvalidOperationException("Source changed during copy.");
            var app = commandData.Application.Application;
            imported = app.OpenIFCDocument(source);
            if (imported is null || imported.IsFamilyDocument)
                throw new InvalidOperationException("Revit could not create an imported project.");
            using (var options = new SaveAsOptions { OverwriteExistingFile = false })
                imported.SaveAs(target, options);
            Exchange.RequireFile(target, ".rvt", null);
            if (Exchange.Hash(source) != before) throw new InvalidOperationException("IFC input changed during conversion.");
            Exchange.WriteManifest(folder, "IFC_to_RVT", source, target, app.VersionNumber);
            TaskDialog.Show("KRAFZEN", "Revit saved a new native RVT from IFC. Inspect geometry, parameters and families; the conversion does not establish native parametric equivalence.\n" + folder);
            return Result.Succeeded;
        }
        catch (Exception ex) { message = ex.Message; return Result.Failed; }
        finally
        {
            if (imported is not null && imported.IsValidObject)
                imported.Close(false);
        }
    }
}
