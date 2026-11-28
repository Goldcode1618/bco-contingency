"""
BCO Subsystem: Office Rescue Engine (office_rescue.py)
Automated non-intrusive rescue of active Microsoft Word, Excel, and PowerPoint documents via COM Interop.
Zero-loss preservation to C:\\Contingency_Backup.
"""

import os
import sys
import datetime
import logging
from typing import Dict, Any, List

import pythoncom
import win32com.client
from pywintypes import com_error

logger = logging.getLogger("BCO.OfficeRescue")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(message)s")


def get_timestamp_str() -> str:
    """Return formatted timestamp string for rescue filenames."""
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S")


def rescue_word_documents(backup_dir: str, dry_run: bool = True, close_apps: bool = True) -> Dict[str, Any]:
    """
    Connect to running Word.Application instance via COM,
    save unsaved active documents without UI prompt (with local SaveAs2 fallback if Save() fails),
    and optionally exit application.
    """
    os.makedirs(backup_dir, exist_ok=True)
    pythoncom.CoInitialize()
    result = {
        "app": "Word",
        "running": False,
        "saved_documents": [],
        "fallback_saved": [],
        "errors": []
    }
    
    try:
        # Connect to existing running instance
        word_app = win32com.client.GetObject(Class="Word.Application")
        result["running"] = True
        logger.info("Attached to running Word.Application instance.")
        
        # Disable display alerts to prevent modal dialog popups
        try:
            word_app.DisplayAlerts = 0  # wdAlertsNone
        except Exception as e:
            logger.warning(f"Failed to set Word DisplayAlerts: {e}")

        docs = word_app.Documents
        doc_count = docs.Count
        logger.info(f"Detected {doc_count} open Word document(s).")
        
        timestamp = get_timestamp_str()
        for idx in range(doc_count, 0, -1):
            try:
                doc = docs.Item(idx)
                doc_name = doc.Name
                is_saved = doc.Saved
                doc_path = doc.Path
                
                logger.info(f"Word Doc #{idx}: '{doc_name}' (Saved: {is_saved}, Path: '{doc_path}')")
                
                if not is_saved or not doc_path or doc_path.strip() == "":
                    # Unsaved or Untitled document
                    if not doc_path or doc_path.strip() == "":
                        safe_name = f"Word_Rescue_{timestamp}_{idx}.docx"
                        target_file = os.path.join(backup_dir, safe_name)
                        if dry_run:
                            logger.info(f"[DRY_RUN] Simulated Word SaveAs2 -> {target_file}")
                        else:
                            doc.SaveAs2(target_file)
                            logger.info(f"Saved untitled Word document as: {target_file}")
                        result["saved_documents"].append(target_file)
                    else:
                        if dry_run:
                            logger.info(f"[DRY_RUN] Simulated Word Save -> {doc.FullName}")
                            result["saved_documents"].append(doc.FullName)
                        else:
                            try:
                                doc.Save()
                                logger.info(f"Saved existing Word document: {doc.FullName}")
                                result["saved_documents"].append(doc.FullName)
                            except Exception as save_err:
                                fallback_file = os.path.join(backup_dir, f"Word_Fallback_{timestamp}_{idx}.docx")
                                logger.warning(
                                    f"Direct Save() failed for Word '{doc_name}' ({save_err}); "
                                    f"attempting local backup fallback SaveAs2 -> {fallback_file}"
                                )
                                doc.SaveAs2(fallback_file)
                                result["saved_documents"].append(fallback_file)
                                result["fallback_saved"].append(fallback_file)
                                logger.info(f"Saved Word fallback backup: {fallback_file}")

                    if not dry_run and close_apps:
                        doc.Close(SaveChanges=False)
            except Exception as doc_err:
                err_msg = f"Error processing Word doc #{idx}: {doc_err}"
                logger.error(err_msg)
                result["errors"].append(err_msg)
                
        if not dry_run and close_apps:
            logger.info("Executing Word.Application Quit().")
            word_app.Quit(SaveChanges=False)
        elif not dry_run:
            logger.info("Pre-sleep save mode: keeping Word open.")
        else:
            logger.info("[DRY_RUN] Word.Application Quit() skipped for non-intrusive simulation.")
            
    except com_error as ce:
        # HRESULT -2147221021: MK_E_UNAVAILABLE (Application not active)
        logger.info("Word.Application is not running or COM server unavailable.")
    except Exception as e:
        err_msg = f"Unexpected error during Word rescue: {e}"
        logger.error(err_msg)
        result["errors"].append(err_msg)
    finally:
        pythoncom.CoUninitialize()
        
    return result


def rescue_excel_documents(backup_dir: str, dry_run: bool = True, close_apps: bool = True) -> Dict[str, Any]:
    """
    Connect to running Excel.Application instance via COM,
    save unsaved active workbooks without UI prompt (with local SaveAs fallback if Save() fails),
    and optionally exit application.
    """
    os.makedirs(backup_dir, exist_ok=True)
    pythoncom.CoInitialize()
    result = {
        "app": "Excel",
        "running": False,
        "saved_documents": [],
        "fallback_saved": [],
        "errors": []
    }
    
    try:
        excel_app = win32com.client.GetObject(Class="Excel.Application")
        result["running"] = True
        logger.info("Attached to running Excel.Application instance.")
        
        try:
            excel_app.DisplayAlerts = False
        except Exception as e:
            logger.warning(f"Failed to set Excel DisplayAlerts: {e}")

        workbooks = excel_app.Workbooks
        wb_count = workbooks.Count
        logger.info(f"Detected {wb_count} open Excel workbook(s).")
        
        timestamp = get_timestamp_str()
        for idx in range(wb_count, 0, -1):
            try:
                wb = workbooks.Item(idx)
                wb_name = wb.Name
                is_saved = wb.Saved
                wb_path = wb.Path
                
                logger.info(f"Excel WB #{idx}: '{wb_name}' (Saved: {is_saved}, Path: '{wb_path}')")
                
                if not is_saved or not wb_path or wb_path.strip() == "":
                    if not wb_path or wb_path.strip() == "":
                        safe_name = f"Excel_Rescue_{timestamp}_{idx}.xlsx"
                        target_file = os.path.join(backup_dir, safe_name)
                        if dry_run:
                            logger.info(f"[DRY_RUN] Simulated Excel SaveAs -> {target_file}")
                        else:
                            wb.SaveAs(target_file)
                            logger.info(f"Saved untitled Excel workbook as: {target_file}")
                        result["saved_documents"].append(target_file)
                    else:
                        if dry_run:
                            logger.info(f"[DRY_RUN] Simulated Excel Save -> {wb.FullName}")
                            result["saved_documents"].append(wb.FullName)
                        else:
                            try:
                                wb.Save()
                                logger.info(f"Saved existing Excel workbook: {wb.FullName}")
                                result["saved_documents"].append(wb.FullName)
                            except Exception as save_err:
                                fallback_file = os.path.join(backup_dir, f"Excel_Fallback_{timestamp}_{idx}.xlsx")
                                logger.warning(
                                    f"Direct Save() failed for Excel '{wb_name}' ({save_err}); "
                                    f"attempting local backup fallback SaveAs -> {fallback_file}"
                                )
                                wb.SaveAs(fallback_file)
                                result["saved_documents"].append(fallback_file)
                                result["fallback_saved"].append(fallback_file)
                                logger.info(f"Saved Excel fallback backup: {fallback_file}")

                    if not dry_run and close_apps:
                        wb.Close(SaveChanges=False)
            except Exception as wb_err:
                err_msg = f"Error processing Excel WB #{idx}: {wb_err}"
                logger.error(err_msg)
                result["errors"].append(err_msg)
                
        if not dry_run and close_apps:
            logger.info("Executing Excel.Application Quit().")
            excel_app.Quit()
        elif not dry_run:
            logger.info("Pre-sleep save mode: keeping Excel open.")
        else:
            logger.info("[DRY_RUN] Excel.Application Quit() skipped for non-intrusive simulation.")
            
    except com_error as ce:
        logger.info("Excel.Application is not running or COM server unavailable.")
    except Exception as e:
        err_msg = f"Unexpected error during Excel rescue: {e}"
        logger.error(err_msg)
        result["errors"].append(err_msg)
    finally:
        pythoncom.CoUninitialize()
        
    return result


def rescue_powerpoint_documents(backup_dir: str, dry_run: bool = True, close_apps: bool = True) -> Dict[str, Any]:
    """
    Connect to running PowerPoint.Application instance via COM,
    save unsaved active presentations without UI prompt to PPT_Rescue_YYYYMMDD_HHMMSS_{idx}.pptx
    (with local SaveAs fallback if Save() fails), and optionally exit application if dry_run is False.
    """
    os.makedirs(backup_dir, exist_ok=True)
    pythoncom.CoInitialize()
    result = {
        "app": "PowerPoint",
        "running": False,
        "saved_documents": [],
        "fallback_saved": [],
        "errors": []
    }
    
    try:
        ppt_app = win32com.client.GetObject(Class="PowerPoint.Application")
        result["running"] = True
        logger.info("Attached to running PowerPoint.Application instance.")
        
        try:
            # ppAlertsNone = 1 in PowerPoint Object Model
            ppt_app.DisplayAlerts = 1
        except Exception as e:
            logger.warning(f"Failed to set PowerPoint DisplayAlerts: {e}")

        presentations = ppt_app.Presentations
        pres_count = presentations.Count
        logger.info(f"Detected {pres_count} open PowerPoint presentation(s).")
        
        timestamp = get_timestamp_str()
        for idx in range(pres_count, 0, -1):
            try:
                pres = presentations.Item(idx)
                pres_name = pres.Name
                is_saved = pres.Saved
                pres_path = pres.Path
                
                logger.info(f"PowerPoint Pres #{idx}: '{pres_name}' (Saved: {is_saved}, Path: '{pres_path}')")
                
                if not is_saved or not pres_path or pres_path.strip() == "":
                    if not pres_path or pres_path.strip() == "":
                        safe_name = f"PPT_Rescue_{timestamp}_{idx}.pptx"
                        target_file = os.path.join(backup_dir, safe_name)
                        if dry_run:
                            logger.info(f"[DRY_RUN] Simulated PowerPoint SaveAs -> {target_file}")
                        else:
                            pres.SaveAs(target_file)
                            logger.info(f"Saved untitled PowerPoint presentation as: {target_file}")
                        result["saved_documents"].append(target_file)
                    else:
                        if dry_run:
                            logger.info(f"[DRY_RUN] Simulated PowerPoint Save -> {pres.FullName}")
                            result["saved_documents"].append(pres.FullName)
                        else:
                            try:
                                pres.Save()
                                logger.info(f"Saved existing PowerPoint presentation: {pres.FullName}")
                                result["saved_documents"].append(pres.FullName)
                            except Exception as save_err:
                                fallback_file = os.path.join(backup_dir, f"PPT_Fallback_{timestamp}_{idx}.pptx")
                                logger.warning(
                                    f"Direct Save() failed for PowerPoint '{pres_name}' ({save_err}); "
                                    f"attempting local backup fallback SaveAs -> {fallback_file}"
                                )
                                pres.SaveAs(fallback_file)
                                result["saved_documents"].append(fallback_file)
                                result["fallback_saved"].append(fallback_file)
                                logger.info(f"Saved PowerPoint fallback backup: {fallback_file}")

                    if not dry_run and close_apps:
                        pres.Close()
            except Exception as pres_err:
                err_msg = f"Error processing PowerPoint pres #{idx}: {pres_err}"
                logger.error(err_msg)
                result["errors"].append(err_msg)
                
        if not dry_run and close_apps:
            logger.info("Executing PowerPoint.Application Quit().")
            ppt_app.Quit()
        elif not dry_run:
            logger.info("Pre-sleep save mode: keeping PowerPoint open.")
        else:
            logger.info("[DRY_RUN] PowerPoint.Application Quit() skipped for non-intrusive simulation.")
            
    except com_error as ce:
        logger.info("PowerPoint.Application is not running or COM server unavailable.")
    except Exception as e:
        err_msg = f"Unexpected error during PowerPoint rescue: {e}"
        logger.error(err_msg)
        result["errors"].append(err_msg)
    finally:
        pythoncom.CoUninitialize()
        
    return result


def execute_office_rescue(
    backup_dir: str = r"C:\Contingency_Backup",
    dry_run: bool = True,
    close_apps: bool = True,
) -> Dict[str, Any]:
    """
    Master entrypoint to rescue all active Office documents (Word, Excel, PowerPoint).
    Ensures backup directory exists and returns aggregated audit dictionary.
    """
    if not os.path.exists(backup_dir):
        os.makedirs(backup_dir, exist_ok=True)
        
    logger.info(f"Starting Office Rescue procedure (Target Dir: {backup_dir}, DryRun: {dry_run}, CloseApps: {close_apps})")
    
    word_res = rescue_word_documents(backup_dir=backup_dir, dry_run=dry_run, close_apps=close_apps)
    excel_res = rescue_excel_documents(backup_dir=backup_dir, dry_run=dry_run, close_apps=close_apps)
    ppt_res = rescue_powerpoint_documents(backup_dir=backup_dir, dry_run=dry_run, close_apps=close_apps)
    
    total_saved = len(word_res["saved_documents"]) + len(excel_res["saved_documents"]) + len(ppt_res["saved_documents"])
    total_errors = len(word_res["errors"]) + len(excel_res["errors"]) + len(ppt_res["errors"])
    
    summary = {
        "status": "COMPLETED",
        "dry_run": dry_run,
        "close_apps": close_apps,
        "backup_directory": backup_dir,
        "total_documents_saved": total_saved,
        "total_errors": total_errors,
        "details": {
            "word": word_res,
            "excel": excel_res,
            "powerpoint": ppt_res
        }
    }
    logger.info(f"Office Rescue completed. Saved documents: {total_saved}, Errors: {total_errors}")
    return summary


if __name__ == "__main__":
    is_dry = "--execute" not in sys.argv
    print(f"--- Running Office Rescue Test (dry_run={is_dry}) ---")
    res = execute_office_rescue(dry_run=is_dry)
    import json
    print(json.dumps(res, indent=2))
