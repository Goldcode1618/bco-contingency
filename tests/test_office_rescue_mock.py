"""
Unit tests for BCO Office Rescue Engine using mock COM objects.
Tests Word, Excel, and PowerPoint rescue procedures, dry-run safety flags,
and error isolation without requiring active Microsoft Office instances.
"""

import os
import sys
from unittest.mock import MagicMock, patch, call
import pytest

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from office_rescue import (
    rescue_word_documents,
    rescue_excel_documents,
    rescue_powerpoint_documents,
    execute_office_rescue
)
from pywintypes import com_error


class TestOfficeRescueMock:
    @pytest.fixture
    def temp_backup_dir(self, tmp_path):
        return str(tmp_path / "BCO_Rescue_Test")

    # --------------------------------------------------------------------------
    # WORD RESCUE TESTS
    # --------------------------------------------------------------------------
    @patch("win32com.client.GetObject")
    def test_word_not_running(self, mock_get_obj, temp_backup_dir):
        # Simulate COM error when Word is not active
        mock_get_obj.side_effect = com_error(None, None, ("Application not running",), None)
        res = rescue_word_documents(backup_dir=temp_backup_dir, dry_run=True)
        assert res["app"] == "Word"
        assert res["running"] is False
        assert len(res["saved_documents"]) == 0
        assert len(res["errors"]) == 0

    @patch("win32com.client.GetObject")
    def test_word_rescue_unsaved_and_dry_run(self, mock_get_obj, temp_backup_dir):
        mock_app = MagicMock()
        mock_doc = MagicMock()
        mock_doc.Name = "Quarterly_Plan.docx"
        mock_doc.Saved = False
        mock_doc.Path = r"C:\Users\AM5\Documents"
        mock_doc.FullName = r"C:\Users\AM5\Documents\Quarterly_Plan.docx"
        
        mock_app.Documents.Count = 1
        mock_app.Documents.Item.return_value = mock_doc
        mock_get_obj.return_value = mock_app

        # 1. Under dry_run = True: strictly non-mutating (must NOT Save, Close, or Quit)
        res_dry = rescue_word_documents(backup_dir=temp_backup_dir, dry_run=True)
        assert res_dry["running"] is True
        assert len(res_dry["saved_documents"]) == 1
        mock_doc.Save.assert_not_called()
        mock_doc.Close.assert_not_called()
        mock_app.Quit.assert_not_called()

        # 2. Under dry_run = False: should save, close, and quit
        mock_doc.reset_mock()
        mock_app.reset_mock()
        mock_doc.Saved = False
        mock_doc.Path = r"C:\Users\AM5\Documents"
        mock_doc.FullName = r"C:\Users\AM5\Documents\Quarterly_Plan.docx"
        
        res_exec = rescue_word_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert res_exec["running"] is True
        mock_doc.Save.assert_called_once()
        mock_doc.Close.assert_called_once_with(SaveChanges=False)
        mock_app.Quit.assert_called_once_with(SaveChanges=False)

    @patch("win32com.client.GetObject")
    def test_word_rescue_untitled_document(self, mock_get_obj, temp_backup_dir):
        mock_app = MagicMock()
        mock_doc = MagicMock()
        mock_doc.Name = "Document1"
        mock_doc.Saved = False
        mock_doc.Path = ""  # Untitled has no path
        
        mock_app.Documents.Count = 1
        mock_app.Documents.Item.return_value = mock_doc
        mock_get_obj.return_value = mock_app

        res = rescue_word_documents(backup_dir=temp_backup_dir, dry_run=True)
        assert len(res["saved_documents"]) == 1
        mock_doc.SaveAs2.assert_not_called()
        assert "Word_Rescue_" in res["saved_documents"][0]

        res_live = rescue_word_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert len(res_live["saved_documents"]) == 1
        mock_doc.SaveAs2.assert_called_once()

    @patch("win32com.client.GetObject")
    def test_word_rescue_multiple_documents_reverse_iteration(self, mock_get_obj, temp_backup_dir):
        """Verifies that multiple open documents are all iterated and saved via reverse iteration."""
        mock_app = MagicMock()
        doc1 = MagicMock(Name="Doc1.docx", Saved=False, Path=r"C:\Docs", FullName=r"C:\Docs\Doc1.docx")
        doc2 = MagicMock(Name="Doc2.docx", Saved=False, Path="", FullName="")  # Untitled
        doc3 = MagicMock(Name="Doc3.docx", Saved=False, Path=r"C:\Docs", FullName=r"C:\Docs\Doc3.docx")
        
        doc_map = {1: doc1, 2: doc2, 3: doc3}
        mock_app.Documents.Count = 3
        mock_app.Documents.Item.side_effect = lambda idx: doc_map[idx]
        mock_get_obj.return_value = mock_app

        res = rescue_word_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert res["running"] is True
        assert len(res["saved_documents"]) == 3
        # Ensure Item was called in reverse order (3, 2, 1)
        mock_app.Documents.Item.assert_has_calls([call(3), call(2), call(1)])
        # Check all documents closed
        doc1.Close.assert_called_once_with(SaveChanges=False)
        doc2.Close.assert_called_once_with(SaveChanges=False)
        doc3.Close.assert_called_once_with(SaveChanges=False)

    # --------------------------------------------------------------------------
    # EXCEL RESCUE TESTS
    # --------------------------------------------------------------------------
    @patch("win32com.client.GetObject")
    def test_excel_rescue_untitled_workbook(self, mock_get_obj, temp_backup_dir):
        mock_app = MagicMock()
        mock_wb = MagicMock()
        mock_wb.Name = "Book1"
        mock_wb.Saved = False
        mock_wb.Path = ""
        
        mock_app.Workbooks.Count = 1
        mock_app.Workbooks.Item.return_value = mock_wb
        mock_get_obj.return_value = mock_app

        res = rescue_excel_documents(backup_dir=temp_backup_dir, dry_run=True)
        assert res["app"] == "Excel"
        assert res["running"] is True
        assert len(res["saved_documents"]) == 1
        mock_wb.SaveAs.assert_not_called()
        assert "Excel_Rescue_" in res["saved_documents"][0]

        res_live = rescue_excel_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert len(res_live["saved_documents"]) == 1
        mock_wb.SaveAs.assert_called_once()

    # --------------------------------------------------------------------------
    # POWERPOINT RESCUE TESTS
    # --------------------------------------------------------------------------
    @patch("win32com.client.GetObject")
    def test_powerpoint_not_running(self, mock_get_obj, temp_backup_dir):
        mock_get_obj.side_effect = com_error(None, None, ("PowerPoint not running",), None)
        res = rescue_powerpoint_documents(backup_dir=temp_backup_dir, dry_run=True)
        assert res["app"] == "PowerPoint"
        assert res["running"] is False
        assert len(res["saved_documents"]) == 0
        assert len(res["errors"]) == 0

    @patch("win32com.client.GetObject")
    def test_powerpoint_rescue_untitled_presentation(self, mock_get_obj, temp_backup_dir):
        mock_app = MagicMock()
        mock_pres = MagicMock()
        mock_pres.Name = "Presentation1"
        mock_pres.Saved = False
        mock_pres.Path = ""
        
        mock_app.Presentations.Count = 1
        mock_app.Presentations.Item.return_value = mock_pres
        mock_get_obj.return_value = mock_app

        res = rescue_powerpoint_documents(backup_dir=temp_backup_dir, dry_run=True)
        assert res["app"] == "PowerPoint"
        assert res["running"] is True
        # Verify ppAlertsNone = 1 was configured
        assert mock_app.DisplayAlerts == 1
        assert len(res["saved_documents"]) == 1
        mock_pres.SaveAs.assert_not_called()
        assert "PPT_Rescue_" in res["saved_documents"][0]
        assert res["saved_documents"][0].endswith(".pptx")

        res_live = rescue_powerpoint_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert len(res_live["saved_documents"]) == 1
        mock_pres.SaveAs.assert_called_once()

    @patch("win32com.client.GetObject")
    def test_powerpoint_rescue_existing_presentation_dry_run_false(self, mock_get_obj, temp_backup_dir):
        mock_app = MagicMock()
        mock_pres = MagicMock()
        mock_pres.Name = "Architecture_Brief.pptx"
        mock_pres.Saved = False
        mock_pres.Path = r"C:\Slides"
        mock_pres.FullName = r"C:\Slides\Architecture_Brief.pptx"
        
        mock_app.Presentations.Count = 1
        mock_app.Presentations.Item.return_value = mock_pres
        mock_get_obj.return_value = mock_app

        res = rescue_powerpoint_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert res["running"] is True
        mock_pres.Save.assert_called_once()
        mock_pres.Close.assert_called_once()
        mock_app.Quit.assert_called_once()
        assert res["saved_documents"] == [r"C:\Slides\Architecture_Brief.pptx"]

    # --------------------------------------------------------------------------
    # MASTER AGGREGATION ENTRYPOINT TEST
    # --------------------------------------------------------------------------
    @patch("office_rescue.rescue_word_documents")
    @patch("office_rescue.rescue_excel_documents")
    @patch("office_rescue.rescue_powerpoint_documents")
    def test_execute_office_rescue_aggregation(self, mock_ppt, mock_excel, mock_word, temp_backup_dir):
        mock_word.return_value = {"app": "Word", "running": True, "saved_documents": ["doc1.docx"], "errors": []}
        mock_excel.return_value = {"app": "Excel", "running": True, "saved_documents": ["sheet1.xlsx"], "errors": []}
        mock_ppt.return_value = {"app": "PowerPoint", "running": True, "saved_documents": ["pres1.pptx"], "errors": []}

        summary = execute_office_rescue(backup_dir=temp_backup_dir, dry_run=True)
        assert summary["status"] == "COMPLETED"
        assert summary["dry_run"] is True
        assert summary["total_documents_saved"] == 3
        assert summary["total_errors"] == 0
        assert "powerpoint" in summary["details"]
        assert summary["details"]["powerpoint"]["saved_documents"] == ["pres1.pptx"]

    @patch("win32com.client.GetObject")
    def test_word_excel_ppt_save_failure_falls_back_to_local_backup(self, mock_get_obj, temp_backup_dir):
        """If direct Save() fails (e.g., OneDrive/Read-Only during blackout), SaveAs2/SaveAs fallback saves locally."""
        # Word fallback
        w_app = MagicMock()
        w_doc = MagicMock(Name="CloudDoc.docx", Saved=False, Path=r"C:\OneDrive", FullName=r"C:\OneDrive\CloudDoc.docx")
        w_doc.Save.side_effect = com_error(None, None, ("Network path unreachable",), None)
        w_app.Documents.Count = 1
        w_app.Documents.Item.return_value = w_doc
        mock_get_obj.return_value = w_app
        res_w = rescue_word_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert len(res_w["saved_documents"]) == 1
        assert len(res_w["fallback_saved"]) == 1
        assert "Word_Fallback_" in res_w["fallback_saved"][0]
        assert len(res_w["errors"]) == 0
        w_doc.SaveAs2.assert_called_once()

        # Excel fallback
        e_app = MagicMock()
        e_wb = MagicMock(Name="CloudBook.xlsx", Saved=False, Path=r"C:\OneDrive", FullName=r"C:\OneDrive\CloudBook.xlsx")
        e_wb.Save.side_effect = com_error(None, None, ("Read-only workbook",), None)
        e_app.Workbooks.Count = 1
        e_app.Workbooks.Item.return_value = e_wb
        mock_get_obj.return_value = e_app
        res_e = rescue_excel_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert len(res_e["saved_documents"]) == 1
        assert len(res_e["fallback_saved"]) == 1
        assert "Excel_Fallback_" in res_e["fallback_saved"][0]
        assert len(res_e["errors"]) == 0
        e_wb.SaveAs.assert_called_once()

        # PowerPoint fallback
        p_app = MagicMock()
        p_pres = MagicMock(Name="CloudDeck.pptx", Saved=False, Path=r"C:\OneDrive", FullName=r"C:\OneDrive\CloudDeck.pptx")
        p_pres.Save.side_effect = com_error(None, None, ("Read-only presentation",), None)
        p_app.Presentations.Count = 1
        p_app.Presentations.Item.return_value = p_pres
        mock_get_obj.return_value = p_app
        res_p = rescue_powerpoint_documents(backup_dir=temp_backup_dir, dry_run=False)
        assert len(res_p["saved_documents"]) == 1
        assert len(res_p["fallback_saved"]) == 1
        assert "PPT_Fallback_" in res_p["fallback_saved"][0]
        assert len(res_p["errors"]) == 0
        p_pres.SaveAs.assert_called_once()

    @patch("win32com.client.GetObject")
    def test_execute_office_rescue_pre_sleep_saves_without_closing_apps(self, mock_get_obj, temp_backup_dir):
        """Pre-sleep mode (dry_run=False, close_apps=False) must save Word/Excel/PPT without closing documents or apps."""
        w_app = MagicMock()
        w_doc = MagicMock(Name="Paper.docx", Saved=False, Path=r"C:\Docs", FullName=r"C:\Docs\Paper.docx")
        w_app.Documents.Count = 1
        w_app.Documents.Item.return_value = w_doc

        e_app = MagicMock()
        e_wb = MagicMock(Name="Data.xlsx", Saved=False, Path=r"C:\Docs", FullName=r"C:\Docs\Data.xlsx")
        e_app.Workbooks.Count = 1
        e_app.Workbooks.Item.return_value = e_wb

        p_app = MagicMock()
        p_pres = MagicMock(Name="Deck.pptx", Saved=False, Path=r"C:\Docs", FullName=r"C:\Docs\Deck.pptx")
        p_app.Presentations.Count = 1
        p_app.Presentations.Item.return_value = p_pres

        mapping = {
            "Word.Application": w_app,
            "Excel.Application": e_app,
            "PowerPoint.Application": p_app,
        }
        mock_get_obj.side_effect = lambda Class=None, **kwargs: mapping[Class]

        summary = execute_office_rescue(backup_dir=temp_backup_dir, dry_run=False, close_apps=False)
        assert summary["status"] == "COMPLETED"
        assert summary["close_apps"] is False
        assert summary["total_documents_saved"] == 3
        assert summary["total_errors"] == 0

        w_doc.Save.assert_called_once()
        w_doc.Close.assert_not_called()
        w_app.Quit.assert_not_called()

        e_wb.Save.assert_called_once()
        e_wb.Close.assert_not_called()
        e_app.Quit.assert_not_called()

        p_pres.Save.assert_called_once()
        p_pres.Close.assert_not_called()
        p_app.Quit.assert_not_called()
