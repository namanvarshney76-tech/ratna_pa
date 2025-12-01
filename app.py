#!/usr/bin/env python3
"""
Instamart Cheque Payment Parser - Streamlit App
Extracts cheque payment data from PDFs and logs to Google Sheets
"""

import streamlit as st
import os
import re
import base64
import json
import time
import tempfile
import pandas as pd
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional
import warnings

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseUpload
import io

# Add LlamaParse import
try:
    from llama_cloud_services import LlamaExtract
    LLAMA_AVAILABLE = True
except ImportError:
    LLAMA_AVAILABLE = False

warnings.filterwarnings("ignore")

# Configure Streamlit page
st.set_page_config(
    page_title="Instamart Cheque Payment Parser",
    page_icon="💰",
    layout="wide",
    initial_sidebar_state="expanded"
)

class ChequePaymentParser:
    def __init__(self):
        self.gmail_service = None
        self.drive_service = None
        self.sheets_service = None
        
        # API scopes
        self.gmail_scopes = ['https://www.googleapis.com/auth/gmail.readonly']
        self.drive_scopes = ['https://www.googleapis.com/auth/drive']
        self.sheets_scopes = ['https://www.googleapis.com/auth/spreadsheets']
        
        # Initialize logs in session state if not exists
        if 'logs' not in st.session_state:
            st.session_state.logs = []
        
        # Initialize config in session state if not exists
        if 'config' not in st.session_state:
            st.session_state.config = {
                'mail': {
                    'gdrive_folder_id': '1i-Yzr32ttVIwKr2ru-4qZrUsWZaIiSrM',
                    'sender': 'automail@ratnadeepretail.com',
                    'search_term': 'Ratnadeep_Mimansa Industries',
                    'attachment_filter': '',
                    'days_back': 300,
                    'max_results': 1000
                },
                'sheet': {
                    'llama_api_key': 'llx-vjmjf0ykEIlSpGOJSGblNxO1wSU8cEYFK63ESxg9FKUrbalT',
                    'llama_agent': 'Ratna',
                    'drive_folder_id': '1-kpEp-qqmfVI0PgSjIT2X3VTHIxpS9UO',
                    'spreadsheet_id': '1fCDHVsOrQrgVmxszOTuUMyKpVs1H-A0UucTfT_0Cn3w',
                    'sheet_range': 'pa',
                    'days_back': 7,
                    'max_files': 500
                },
                'workflow_log': {
                    'spreadsheet_id': '1fCDHVsOrQrgVmxszOTuUMyKpVs1H-A0UucTfT_0Cn3w',
                    'sheet_range': 'ratna_logs'
                }
            }
    
    def log(self, message: str, level: str = "INFO"):
        """Add log entry with timestamp to session state"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = {
            "timestamp": timestamp, 
            "level": level.upper(), 
            "message": message
        }
        
        # Add to session state logs
        if 'logs' not in st.session_state:
            st.session_state.logs = []
        
        st.session_state.logs.append(log_entry)
        
        # Keep only last 100 logs to prevent memory issues
        if len(st.session_state.logs) > 100:
            st.session_state.logs = st.session_state.logs[-100:]
    
    def get_logs(self):
        """Get logs from session state"""
        return st.session_state.get('logs', [])
    
    def clear_logs(self):
        """Clear all logs"""
        st.session_state.logs = []
    
    def get_config(self):
        """Get configuration from session state"""
        return st.session_state.get('config', {
            'mail': {
                'gdrive_folder_id': '1i-Yzr32ttVIwKr2ru-4qZrUsWZaIiSrM',
                'sender': 'automail@ratnadeepretail.com',
                'search_term': 'Ratnadeep_Mimansa Industries',
                'attachment_filter': '',
                'days_back': 300,
                'max_results': 1000
            },
            'sheet': {
                'llama_api_key': 'llx-vjmjf0ykEIlSpGOJSGblNxO1wSU8cEYFK63ESxg9FKUrbalT',
                'llama_agent': 'Ratna',
                'drive_folder_id': '1-kpEp-qqmfVI0PgSjIT2X3VTHIxpS9UO',
                'spreadsheet_id': '1fCDHVsOrQrgVmxszOTuUMyKpVs1H-A0UucTfT_0Cn3w',
                'sheet_range': 'pa',
                'days_back': 7,
                'max_files': 500
            },
            'workflow_log': {
                'spreadsheet_id': '1fCDHVsOrQrgVmxszOTuUMyKpVs1H-A0UucTfT_0Cn3w',
                'sheet_range': 'ratna_logs'
            }
        })
    
    def update_config(self, new_config: Dict):
        """Update configuration in session state"""
        st.session_state.config = new_config
    
    def authenticate_from_secrets(self, progress_bar, status_text):
        """Authenticate using Streamlit secrets with web-based OAuth flow"""
        try:
            self.log("Starting authentication process...", "INFO")
            status_text.text("Authenticating with Google APIs...")
            progress_bar.progress(10)
            
            # Check for existing token in session state
            if 'oauth_token' in st.session_state:
                try:
                    combined_scopes = list(set(self.gmail_scopes + self.drive_scopes + self.sheets_scopes))
                    creds = Credentials.from_authorized_user_info(st.session_state.oauth_token, combined_scopes)
                    if creds and creds.valid:
                        progress_bar.progress(50)
                        # Build services
                        self.gmail_service = build('gmail', 'v1', credentials=creds)
                        self.drive_service = build('drive', 'v3', credentials=creds)
                        self.sheets_service = build('sheets', 'v4', credentials=creds)
                        progress_bar.progress(100)
                        self.log("Authentication successful using cached token!", "SUCCESS")
                        status_text.text("Authentication successful!")
                        return True
                    elif creds and creds.expired and creds.refresh_token:
                        creds.refresh(Request())
                        st.session_state.oauth_token = json.loads(creds.to_json())
                        # Build services
                        self.gmail_service = build('gmail', 'v1', credentials=creds)
                        self.drive_service = build('drive', 'v3', credentials=creds)
                        self.sheets_service = build('sheets', 'v4', credentials=creds)
                        progress_bar.progress(100)
                        self.log("Authentication successful after token refresh!", "SUCCESS")
                        status_text.text("Authentication successful!")
                        return True
                except Exception as e:
                    self.log(f"Cached token invalid: {str(e)}", "WARNING")
            
            # Use Streamlit secrets for OAuth
            if "google" in st.secrets and "credentials_json" in st.secrets["google"]:
                creds_data = json.loads(st.secrets["google"]["credentials_json"])
                combined_scopes = list(set(self.gmail_scopes + self.drive_scopes + self.sheets_scopes))
                
                # Configure for web application
                flow = Flow.from_client_config(
                    client_config=creds_data,
                    scopes=combined_scopes,
                    redirect_uri=st.secrets.get("redirect_uri", "https://cheque-payment-parser.streamlit.app/")
                )
                
                # Generate authorization URL
                auth_url, _ = flow.authorization_url(prompt='consent')
                
                # Check for callback code
                query_params = st.query_params
                if "code" in query_params:
                    try:
                        code = query_params["code"]
                        flow.fetch_token(code=code)
                        creds = flow.credentials
                        
                        # Save credentials in session state
                        st.session_state.oauth_token = json.loads(creds.to_json())
                        
                        progress_bar.progress(50)
                        # Build services
                        self.gmail_service = build('gmail', 'v1', credentials=creds)
                        self.drive_service = build('drive', 'v3', credentials=creds)
                        self.sheets_service = build('sheets', 'v4', credentials=creds)
                        
                        progress_bar.progress(100)
                        self.log("OAuth authentication successful!", "SUCCESS")
                        status_text.text("Authentication successful!")
                        
                        # Clear the code from URL
                        st.query_params.clear()
                        return True
                    except Exception as e:
                        self.log(f"OAuth authentication failed: {str(e)}", "ERROR")
                        st.error(f"Authentication failed: {str(e)}")
                        return False
                else:
                    # Show authorization link
                    st.markdown("### Google Authentication Required")
                    st.markdown(f"[Click here to authorize with Google]({auth_url})")
                    self.log("Waiting for user to authorize application", "INFO")
                    st.info("Click the link above to authorize, you'll be redirected back automatically")
                    st.stop()
            else:
                self.log("Google credentials missing in Streamlit secrets", "ERROR")
                st.error("Google credentials missing in Streamlit secrets")
                return False
                
        except Exception as e:
            self.log(f"Authentication failed: {str(e)}", "ERROR")
            st.error(f"Authentication failed: {str(e)}")
            return False
    
    def search_emails(self, config: Dict) -> List[Dict]:
        """Search for emails with attachments"""
        try:
            query_parts = ["has:attachment"]
            
            if config['sender']:
                query_parts.append(f'from:"{config["sender"]}"')  
            
            if config['search_term']:
                if "," in config['search_term']:
                    keywords = [k.strip() for k in config['search_term'].split(",")]
                    keyword_query = " OR ".join([f'"{k}"' for k in keywords if k])
                    if keyword_query:
                        query_parts.append(f"({keyword_query})")
                else:
                    query_parts.append(f'"{config["search_term"]}"')
            
            start_date = datetime.now() - timedelta(days=config['days_back'])
            query_parts.append(f"after:{start_date.strftime('%Y/%m/%d')}")
            
            query = " ".join(query_parts)
            self.log(f"[SEARCH] Searching Gmail with query: {query}")
            
            result = self.gmail_service.users().messages().list(
                userId='me', q=query, maxResults=config['max_results']
            ).execute()
            
            messages = result.get('messages', [])
            self.log(f"[SEARCH] Found {len(messages)} emails matching criteria")
            
            return messages
            
        except Exception as e:
            self.log(f"[ERROR] Email search failed: {str(e)}")
            return []
    
    def get_email_details(self, message_id: str) -> Dict:
        """Get email details including sender and subject"""
        try:
            message = self.gmail_service.users().messages().get(
                userId='me', id=message_id, format='metadata'
            ).execute()
            
            headers = message['payload'].get('headers', [])
            
            details = {
                'id': message_id,
                'sender': next((h['value'] for h in headers if h['name'] == "From"), "Unknown"),
                'subject': next((h['value'] for h in headers if h['name'] == "Subject"), "(No Subject)"),
                'date': next((h['value'] for h in headers if h['name'] == "Date"), "")
            }
            
            return details
            
        except Exception as e:
            self.log(f"[ERROR] Failed to get email details for {message_id}: {str(e)}")
            return {}
    
    def sanitize_filename(self, filename: str) -> str:
        """Clean up filenames to be safe for all operating systems"""
        cleaned = re.sub(r'[<>:"/\\|?*]', '_', filename)
        if len(cleaned) > 100:
            name_parts = cleaned.split('.')
            if len(name_parts) > 1:
                extension = name_parts[-1]
                base_name = '.'.join(name_parts[:-1])
                cleaned = f"{base_name[:95]}.{extension}"
            else:
                cleaned = cleaned[:100]
        return cleaned
    
    def classify_extension(self, filename: str) -> str:
        """Categorize file by extension"""
        if not filename or '.' not in filename:
            return "Other"
            
        ext = filename.split(".")[-1].lower()
        
        type_map = {
            "pdf": "PDFs",
            "doc": "Documents", "docx": "Documents", "txt": "Documents",
            "xls": "Spreadsheets", "xlsx": "Spreadsheets", "csv": "Spreadsheets",
            "jpg": "Images", "jpeg": "Images", "png": "Images", "gif": "Images",
            "ppt": "Presentations", "pptx": "Presentations",
            "zip": "Archives", "rar": "Archives", "7z": "Archives",
        }
        
        return type_map.get(ext, "Other")
    
    def create_drive_folder(self, folder_name: str, parent_folder_id: Optional[str] = None) -> str:
        """Create a folder in Google Drive"""
        try:
            query = f"name='{folder_name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
            if parent_folder_id:
                query += f" and '{parent_folder_id}' in parents"
            
            existing = self.drive_service.files().list(q=query, fields='files(id, name)').execute()
            files = existing.get('files', [])
            
            if files:
                folder_id = files[0]['id']
                self.log(f"[DRIVE] Using existing folder: {folder_name} (ID: {folder_id})")
                return folder_id
            
            folder_metadata = {
                'name': folder_name,
                'mimeType': 'application/vnd.google-apps.folder'
            }
            
            if parent_folder_id:
                folder_metadata['parents'] = [parent_folder_id]
            
            folder = self.drive_service.files().create(
                body=folder_metadata,
                fields='id'
            ).execute()
            
            folder_id = folder.get('id')
            self.log(f"[DRIVE] Created Google Drive folder: {folder_name} (ID: {folder_id})")
            
            return folder_id
            
        except Exception as e:
            self.log(f"[ERROR] Failed to create folder {folder_name}: {str(e)}")
            return ""
    
    def upload_to_drive(self, file_data: bytes, filename: str, folder_id: str) -> bool:
        """Upload file to Google Drive"""
        try:
            query = f"name='{filename}' and '{folder_id}' in parents and trashed=false"
            existing = self.drive_service.files().list(q=query, fields='files(id, name)').execute()
            files = existing.get('files', [])
            
            if files:
                self.log(f"[DRIVE] File already exists, skipping: {filename}")
                return True
            
            file_metadata = {
                'name': filename,
                'parents': [folder_id] if folder_id else []
            }
            
            media = MediaIoBaseUpload(
                io.BytesIO(file_data),
                mimetype='application/octet-stream',
                resumable=True
            )
            
            file = self.drive_service.files().create(
                body=file_metadata,
                media_body=media,
                fields='id'
            ).execute()
            
            self.log(f"[DRIVE] Uploaded to Drive: {filename}")
            return True
            
        except Exception as e:
            self.log(f"[ERROR] Failed to upload {filename}: {str(e)}")
            return False
    
    def process_attachment(self, message_id: str, part: Dict, sender_info: Dict, 
                          search_term: str, base_folder_id: str, attachment_filter: str) -> bool:
        """Process and upload a single attachment"""
        try:
            filename = part.get("filename", "")
            if not filename:
                return False
            
            if attachment_filter and attachment_filter.lower() not in filename.lower():
                self.log(f"[SKIPPED] Attachment {filename} does not contain '{attachment_filter}'")
                return False
            
            clean_filename = self.sanitize_filename(filename)
            final_filename = clean_filename

            attachment_id = part["body"].get("attachmentId")
            if not attachment_id:
                return False
            
            att = self.gmail_service.users().messages().attachments().get(
                userId='me', messageId=message_id, id=attachment_id
            ).execute()
            
            if not att.get("data"):
                return False
            
            file_data = base64.urlsafe_b64decode(att["data"].encode("UTF-8"))
            
            search_folder_name = search_term if search_term else "all-attachments"
            file_type_folder = self.classify_extension(filename)
            
            search_folder_id = self.create_drive_folder(search_folder_name, base_folder_id)
            type_folder_id = self.create_drive_folder(file_type_folder, search_folder_id)
            
            success = self.upload_to_drive(file_data, final_filename, type_folder_id)
            
            if success:
                self.log(f"[SUCCESS] Processed attachment: {filename}")
            
            return success
            
        except Exception as e:
            self.log(f"[ERROR] Failed to process attachment {part.get('filename', 'unknown')}: {str(e)}")
            return False
    
    def extract_attachments_from_email(self, message_id: str, payload: Dict, 
                                     sender_info: Dict, search_term: str, 
                                     base_folder_id: str, attachment_filter: str) -> int:
        """Recursively extract all attachments from an email"""
        processed_count = 0
        
        if "parts" in payload:
            for part in payload["parts"]:
                processed_count += self.extract_attachments_from_email(
                    message_id, part, sender_info, search_term, base_folder_id, attachment_filter
                )
        
        elif payload.get("filename") and "attachmentId" in payload.get("body", {}):
            if self.process_attachment(message_id, payload, sender_info, search_term, base_folder_id, attachment_filter):
                processed_count += 1
        
        return processed_count
    
    def process_mail_to_drive_workflow(self, config: dict, progress_callback=None, status_callback=None):
        """Process Mail to Drive workflow"""
        try:
            if status_callback:
                status_callback("Starting Mail to Drive workflow...")
            
            self.log("[START] Starting Gmail to Google Drive automation")
            
            emails = self.search_emails(config)
            
            if progress_callback:
                progress_callback(25)
            
            if not emails:
                self.log("[INFO] No emails found matching criteria")
                return {'success': True, 'processed': 0, 'total_attachments': 0, 'failed': 0}
            
            if status_callback:
                status_callback(f"Found {len(emails)} emails. Processing attachments...")
            
            base_folder_name = f"Gmail_Attachments"
            base_folder_id = self.create_drive_folder(base_folder_name, config.get('gdrive_folder_id'))
            if not base_folder_id:
                self.log("[ERROR] Failed to create base folder in Google Drive")
                return {'success': False, 'processed': 0, 'total_attachments': 0, 'failed': 0}
            
            if progress_callback:
                progress_callback(50)
            
            stats = {
                'total_emails': len(emails),
                'processed_emails': 0,
                'total_attachments': 0,
                'successful_uploads': 0,
                'failed_uploads': 0
            }
            
            self.log(f"[PROCESS] Processing {len(emails)} emails...")
            
            for i, email in enumerate(emails, 1):
                try:
                    if status_callback:
                        status_callback(f"Processing email {i}/{len(emails)}")
                    
                    sender_info = self.get_email_details(email['id'])
                    if not sender_info:
                        continue
                    
                    message = self.gmail_service.users().messages().get(
                        userId='me', id=email['id']
                    ).execute()
                    
                    if not message or not message.get('payload'):
                        continue
                    
                    attachment_count = self.extract_attachments_from_email(
                        email['id'], message['payload'], sender_info, config['search_term'], base_folder_id, config['attachment_filter']
                    )
                    
                    stats['total_attachments'] += attachment_count
                    stats['successful_uploads'] += attachment_count
                    stats['processed_emails'] += 1
                    
                    subject = sender_info.get('subject', 'No Subject')[:50]
                    self.log(f"[PROCESS] Found {attachment_count} attachments in email: {subject}")
                    
                    if progress_callback:
                        progress = 50 + (i / len(emails)) * 45
                        progress_callback(int(progress))
                    
                except Exception as e:
                    self.log(f"[ERROR] Failed to process email {email.get('id', 'unknown')}: {str(e)}")
                    stats['failed_uploads'] += 1
            
            if progress_callback:
                progress_callback(100)
            
            if status_callback:
                status_callback(f"Mail to Drive workflow completed! Processed {stats['total_attachments']} attachments")
            
            self.log("[COMPLETE] Mail to Drive workflow complete!")
            self.log(f"[STATS] Emails processed: {stats['processed_emails']}/{stats['total_emails']}")
            self.log(f"[STATS] Total attachments: {stats['total_attachments']}")
            self.log(f"[STATS] Successful uploads: {stats['successful_uploads']}")
            self.log(f"[STATS] Failed uploads: {stats['failed_uploads']}")
            
            return {
                'success': True, 
                'processed': stats['processed_emails'], 
                'total_attachments': stats['successful_uploads'],
                'failed': stats['failed_uploads']
            }
            
        except Exception as e:
            self.log(f"Mail to Drive workflow failed: {str(e)}", "ERROR")
            return {'success': False, 'processed': 0, 'total_attachments': 0, 'failed': 0}
    
    def list_drive_files(self, folder_id: str, days_back: int = 1) -> List[Dict]:
        """List all PDF files in a Google Drive folder filtered by creation date"""
        try:
            start_datetime = datetime.utcnow() - timedelta(days=days_back - 1)
            start_str = start_datetime.strftime('%Y-%m-%dT00:00:00Z')
            query = f"'{folder_id}' in parents and mimeType='application/pdf' and trashed=false and createdTime >= '{start_str}'"
            
            files = []
            page_token = None

            while True:
                results = self.drive_service.files().list(
                    q=query,
                    fields="nextPageToken, files(id, name, mimeType, createdTime, modifiedTime)",
                    orderBy="createdTime desc",
                    pageToken=page_token,
                    pageSize=100
                ).execute()
                
                files.extend(results.get('files', []))
                page_token = results.get('nextPageToken', None)
                
                if page_token is None:
                    break

            self.log(f"[DRIVE] Found {len(files)} PDF files in folder {folder_id} (last {days_back} days)")
            
            return files
        except Exception as e:
            self.log(f"[ERROR] Failed to list files in folder {folder_id}: {str(e)}")
            return []
    
    def download_from_drive(self, file_id: str, file_name: str) -> bytes:
        """Download a file from Google Drive"""
        try:
            request = self.drive_service.files().get_media(fileId=file_id)
            file_data = request.execute()
            return file_data
        except Exception as e:
            self.log(f"[ERROR] Failed to download file {file_name}: {str(e)}")
            return b""
    
    def append_to_google_sheet(self, spreadsheet_id: str, range_name: str, values: List[List[Any]]) -> bool:
        """Append data to a Google Sheet with retry mechanism"""
        max_retries = 3
        wait_time = 2
        
        for attempt in range(1, max_retries + 1):
            try:
                body = {'values': values}
                result = self.sheets_service.spreadsheets().values().append(
                    spreadsheetId=spreadsheet_id, 
                    range=range_name,
                    valueInputOption='USER_ENTERED', 
                    body=body
                ).execute()
                
                updated_cells = result.get('updates', {}).get('updatedCells', 0)
                self.log(f"[SHEETS] Appended {updated_cells} cells to Google Sheet")
                return True
            except Exception as e:
                if attempt < max_retries:
                    self.log(f"[SHEETS] Attempt {attempt} failed: {str(e)}")
                    time.sleep(wait_time)
                else:
                    self.log(f"[ERROR] Failed to append to Google Sheet: {str(e)}")
                    return False
        return False
    
    def get_sheet_headers(self, spreadsheet_id: str, sheet_name: str) -> List[str]:
        """Get existing headers from Google Sheet"""
        try:
            result = self.sheets_service.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id,
                range=f"{sheet_name}!A1:Z1",
                majorDimension="ROWS"
            ).execute()
            values = result.get('values', [])
            return values[0] if values else []
        except Exception as e:
            self.log(f"[SHEETS] No existing headers or error: {str(e)}")
            return []
    
    def safe_extract(self, agent, file_path: str, retries: int = 3, wait_time: int = 2):
        """Retry-safe extraction to handle server disconnections"""
        for attempt in range(1, retries + 1):
            try:
                result = agent.extract(file_path)
                return result
            except Exception as e:
                self.log(f"Attempt {attempt} failed for {file_path}: {e}")
                time.sleep(wait_time)
        raise Exception(f"Extraction failed after {retries} attempts for {file_path}")
    
    def process_cheque_payment_data(self, extracted_data: Dict, file_info: Dict) -> List[Dict]:
        """Process extracted cheque payment data to match the specified JSON structure"""
        rows = []
        
        cheque_data = extracted_data
        
        if not cheque_data:
            self.log(f"[WARNING] No data found in {file_info['name']}")
            return rows
        
        cheque_number = cheque_data.get('cheque_number', '')
        cheque_date = cheque_data.get('cheque_date', '')
        
        invoices_paid = cheque_data.get('invoices_paid', [])
        if not invoices_paid:
            invoices_paid = cheque_data.get('invoice_details', [])
        
        if not invoices_paid:
            self.log(f"[WARNING] No invoices_paid or invoice_details found in {file_info['name']}")
            return rows
        
        self.log(f"[DEBUG] Processing {len(invoices_paid)} invoices from cheque {cheque_number} in {file_info['name']}")
        
        for invoice in invoices_paid:
            if not isinstance(invoice, dict):
                continue
                
            row = {
                "cheque_number": cheque_number,
                "cheque_date": cheque_date,
                "supplier_invoice_number": invoice.get('supplier_invoice_number', ''),
                "invoice_date": invoice.get('invoice_date', ''),
                "paid_amount": invoice.get('paid_amount', ''),
                "source_file": file_info['name'],
                "processed_date": time.strftime("%Y-%m-%d %H:%M:%S"),
                "drive_file_id": file_info['id'],
                "run_id": extracted_data.get('run_id', ''),
                "extraction_agent_id": extracted_data.get('extraction_agent_id', '')
            }
            
            cleaned_row = {k: v for k, v in row.items() if v not in ["", None]}
            rows.append(cleaned_row)
        
        self.log(f"[DEBUG] Created {len(rows)} rows from {len(invoices_paid)} invoices")
        return rows

    def debug_extraction_structure(self, extraction_result, filename: str):
        """Debug helper to understand extraction structure"""
        self.log(f"[DEBUG] ===== EXTRACTION STRUCTURE FOR {filename} =====")
        
        def log_structure(obj, indent=0):
            prefix = "  " * indent
            if isinstance(obj, list):
                self.log(f"{prefix}List with {len(obj)} items")
                if obj:
                    log_structure(obj[0], indent + 1)
            elif isinstance(obj, dict):
                self.log(f"{prefix}Dict with keys: {list(obj.keys())}")
                for key in ["data", "invoices_paid"]:
                    if key in obj:
                        if key == "invoices_paid" and isinstance(obj[key], list):
                            self.log(f"{prefix}  -> {key}: {len(obj[key])} items")
                        else:
                            self.log(f"{prefix}  -> {key}: present")
            elif hasattr(obj, 'data'):
                self.log(f"{prefix}Object with .data attribute")
                log_structure(obj.data, indent + 1)
            else:
                self.log(f"{prefix}Type: {type(obj)}")
        
        log_structure(extraction_result)
        self.log(f"[DEBUG] ===== END STRUCTURE =====")
    
    def get_existing_source_files(self, spreadsheet_id: str, sheet_range: str) -> set:
        """Get set of existing source_file from Google Sheet"""
        try:
            result = self.sheets_service.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id,
                range=sheet_range,
                majorDimension="ROWS"
            ).execute()
            
            values = result.get('values', [])
            if not values:
                return set()
            
            headers = values[0]
            if "source_file" not in headers:
                self.log("No 'source_file' column found in sheet", "WARNING")
                return set()
            
            name_index = headers.index("source_file")
            existing_names = {row[name_index] for row in values[1:] if len(row) > name_index and row[name_index]}
            
            self.log(f"Found {len(existing_names)} existing file names in sheet", "INFO")
            return existing_names
            
        except Exception as e:
            self.log(f"Failed to get existing file names: {str(e)}", "ERROR")
            return set()
    
    def update_headers(self, spreadsheet_id: str, sheet_name: str, new_headers: List[str]) -> bool:
        """Update the header row with new columns"""
        try:
            body = {'values': [new_headers]}
            result = self.sheets_service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"{sheet_name}!A1:{chr(64 + len(new_headers))}1",
                valueInputOption='USER_ENTERED',
                body=body
            ).execute()
            self.log(f"Updated headers with {len(new_headers)} columns")
            return True
        except Exception as e:
            self.log(f"[ERROR] Failed to update headers: {str(e)}")
            return False
    
    def process_cheque_payments_workflow(self, config: dict, progress_callback=None, status_callback=None, skip_existing: bool = True):
        """Process Cheque Payments workflow"""
        stats = {
            'total_pdfs': 0,
            'processed_pdfs': 0,
            'failed_pdfs': 0,
            'skipped_pdfs': 0,
            'rows_added': 0
        }
        
        if not LLAMA_AVAILABLE:
            self.log("[ERROR] LlamaParse not available. Install with: pip install llama-cloud-services")
            return stats
        
        try:
            if status_callback:
                status_callback("Starting Cheque Payments workflow...")
            
            self.log("Starting Cheque Payments workflow with LlamaParse", "INFO")
            
            os.environ["LLAMA_CLOUD_API_KEY"] = config['llama_api_key']
            extractor = LlamaExtract()
            agent = extractor.get_agent(name=config['llama_agent'])
            
            if agent is None:
                self.log(f"[ERROR] Could not find agent '{config['llama_agent']}'. Check dashboard.")
                return stats
            
            self.log("LlamaParse agent found")
            
            sheet_name = config['sheet_range'].split('!')[0]
            
            existing_names = set()
            if skip_existing:
                existing_names = self.get_existing_source_files(config['spreadsheet_id'], config['sheet_range'])
                self.log(f"Skipping {len(existing_names)} already processed files", "INFO")
            
            pdf_files = self.list_drive_files(config['drive_folder_id'], config.get('days_back', 7))
            stats['total_pdfs'] = len(pdf_files)
            
            if skip_existing:
                original_count = len(pdf_files)
                pdf_files = [f for f in pdf_files if f['name'] not in existing_names]
                stats['skipped_pdfs'] = original_count - len(pdf_files)
                self.log(f"After filtering, {len(pdf_files)} PDFs to process", "INFO")
            
            max_files = config.get('max_files')
            if max_files is not None:
                pdf_files = pdf_files[:max_files]
                self.log(f"Limited to {len(pdf_files)} PDFs after max_files limit", "INFO")
            
            if progress_callback:
                progress_callback(25)
            
            if not pdf_files:
                self.log("[INFO] No PDF files found to process")
                return stats
            
            if status_callback:
                status_callback(f"Found {len(pdf_files)} PDF files. Processing...")
            
            self.log(f"Found {len(pdf_files)} PDF files to process")
            
            headers = self.get_sheet_headers(config['spreadsheet_id'], sheet_name)
            headers_set = False

            for i, pdf_file in enumerate(pdf_files):
                try:
                    if status_callback:
                        status_callback(f"Processing PDF {i+1}/{len(pdf_files)}: {pdf_file['name']}")
                    
                    self.log(f"Processing: {pdf_file['name']}")
                    
                    file_data = self.download_from_drive(pdf_file['id'], pdf_file['name'])
                    if not file_data:
                        self.log(f"[ERROR] Failed to download {pdf_file['name']}")
                        stats['failed_pdfs'] += 1
                        continue
                    
                    # Save PDF to temporary file
                    with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as tmp_file:
                        tmp_file.write(file_data)
                        tmp_path = tmp_file.name
                    
                    try:
                        extraction_result = self.safe_extract(agent, tmp_path)
                        self.debug_extraction_structure(extraction_result, pdf_file['name'])

                        self.log(f"[DEBUG] Extraction result type: {type(extraction_result)}")

                        # Handle different return formats from LlamaExtract
                        all_extracted_data = []

                        if isinstance(extraction_result, list):
                            self.log(f"[DEBUG] Received list with {len(extraction_result)} result objects")
                            for idx, r in enumerate(extraction_result):
                                if hasattr(r, 'data'):
                                    data = r.data
                                    if isinstance(data, list):
                                        all_extracted_data.extend(data)
                                        self.log(f"[DEBUG] Result {idx}: extracted .data attribute (list with {len(data)} items)")
                                    else:
                                        all_extracted_data.append(data)
                                        self.log(f"[DEBUG] Result {idx}: extracted .data attribute")
                                elif isinstance(r, dict):
                                    all_extracted_data.append(r)
                                    self.log(f"[DEBUG] Result {idx}: is dict")
                                else:
                                    all_extracted_data.append(r)
                                    self.log(f"[DEBUG] Result {idx}: type {type(r)}")
                        else:
                            if hasattr(extraction_result, 'data'):
                                data = extraction_result.data
                                if isinstance(data, list):
                                    all_extracted_data = data
                                    self.log(f"[DEBUG] Single result: extracted .data attribute (list with {len(data)} items)")
                                else:
                                    all_extracted_data = [data]
                                    self.log(f"[DEBUG] Single result: extracted .data attribute")
                            elif isinstance(extraction_result, dict):
                                all_extracted_data = [extraction_result]
                                self.log(f"[DEBUG] Single result: is dict")
                            else:
                                all_extracted_data = [extraction_result]
                                self.log(f"[DEBUG] Single result: type {type(extraction_result)}")

                        # Process all pages/chunks and accumulate rows
                        rows_data = []
                        total_invoices_found = 0

                        for page_idx, extracted_data in enumerate(all_extracted_data):
                            self.log(f"[DEBUG] Processing chunk {page_idx + 1}/{len(all_extracted_data)}")
                            
                            if isinstance(extracted_data, dict):
                                self.log(f"[DEBUG] Available keys: {list(extracted_data.keys())}")
                                
                                invoices_in_chunk = 0
                                if 'invoices_paid' in extracted_data:
                                    invoices_in_chunk = len(extracted_data['invoices_paid'])
                                    self.log(f"[DEBUG] Found {invoices_in_chunk} invoices in 'invoices_paid'")
                                elif 'invoice_details' in extracted_data:
                                    invoices_in_chunk = len(extracted_data['invoice_details'])
                                    self.log(f"[DEBUG] Found {invoices_in_chunk} invoices in 'invoice_details'")
                                
                                total_invoices_found += invoices_in_chunk
                                
                                chunk_rows = self.process_cheque_payment_data(extracted_data, pdf_file)
                                rows_data.extend(chunk_rows)
                                self.log(f"[DEBUG] Chunk {page_idx + 1} produced {len(chunk_rows)} rows")
                            else:
                                self.log(f"[WARNING] Chunk {page_idx + 1} is not a dict: {type(extracted_data)}")
                        
                        self.log(f"[INFO] Total invoices found: {total_invoices_found}, Total rows created: {len(rows_data)}")
                        
                        if not rows_data:
                            self.log(f"[SKIP] No invoices found in {pdf_file['name']}")
                            stats['failed_pdfs'] += 1
                            continue
                        
                        if not headers_set:
                            all_keys = set()
                            for row in rows_data:
                                all_keys.update(row.keys())
                            
                            new_headers = sorted(list(all_keys))
                            
                            if headers:
                                combined = list(dict.fromkeys(headers + new_headers))
                                if combined != headers:
                                    self.update_headers(config['spreadsheet_id'], sheet_name, combined)
                                    headers = combined
                            else:
                                self.update_headers(config['spreadsheet_id'], sheet_name, new_headers)
                                headers = new_headers
                            
                            headers_set = True
                        
                        sheet_rows = []
                        for row_dict in rows_data:
                            row_values = [row_dict.get(h, "") for h in headers]
                            sheet_rows.append(row_values)
                        
                        if self.append_to_google_sheet(config['spreadsheet_id'], config['sheet_range'], sheet_rows):
                            stats['rows_added'] += len(sheet_rows)
                            stats['processed_pdfs'] += 1
                            self.log(f"[SUCCESS] Processed {pdf_file['name']}: {len(sheet_rows)} rows added")
                        else:
                            stats['failed_pdfs'] += 1
                            self.log(f"[ERROR] Failed to append data for {pdf_file['name']}")
                    
                    finally:
                        # Clean up temporary file
                        if os.path.exists(tmp_path):
                            os.remove(tmp_path)
                            self.log(f"[DEBUG] Cleaned up temporary file: {tmp_path}")
                    
                    if progress_callback:
                        progress = 25 + ((i + 1) / len(pdf_files)) * 70
                        progress_callback(int(progress))
                    
                except Exception as e:
                    self.log(f"[ERROR] Failed to process {pdf_file.get('name', 'unknown')}: {str(e)}")
                    stats['failed_pdfs'] += 1
            
            if progress_callback:
                progress_callback(100)
            
            if status_callback:
                status_callback(f"Cheque Payments workflow completed! Processed {stats['processed_pdfs']} PDFs, added {stats['rows_added']} rows")
            
            self.log("[COMPLETE] Cheque Payments workflow complete!")
            self.log(f"[STATS] PDFs processed: {stats['processed_pdfs']}/{stats['total_pdfs']}")
            self.log(f"[STATS] PDFs skipped: {stats['skipped_pdfs']}")
            self.log(f"[STATS] PDFs failed: {stats['failed_pdfs']}")
            self.log(f"[STATS] Total rows added: {stats['rows_added']}")
            
            return stats
            
        except Exception as e:
            self.log(f"Cheque Payments workflow failed: {str(e)}", "ERROR")
            return stats
    
    def log_workflow_to_sheet(self, workflow_name: str, start_time: datetime, 
                             end_time: datetime, stats: dict):
        """Log workflow execution details to Google Sheet"""
        try:
            duration = (end_time - start_time).total_seconds()
            duration_str = f"{duration:.2f}s"
            
            if duration >= 60:
                minutes = int(duration // 60)
                seconds = int(duration % 60)
                duration_str = f"{minutes}m {seconds}s"
            
            log_row = [
                start_time.strftime("%Y-%m-%d %H:%M:%S"),
                end_time.strftime("%Y-%m-%d %H:%M:%S"),
                duration_str,
                workflow_name,
                stats.get('processed', stats.get('processed_pdfs', 0)),
                stats.get('total_attachments', stats.get('rows_added', 0)),
                stats.get('failed', stats.get('failed_pdfs', 0)),
                stats.get('skipped_pdfs', 0),
                "Success" if stats.get('success', stats.get('processed_pdfs', 0) > 0) else "Failed"
            ]
            
            config = self.get_config()
            log_config = config['workflow_log']
            
            headers = self.get_sheet_headers(log_config['spreadsheet_id'], log_config['sheet_range'])
            if not headers:
                header_row = [
                    "Start Time", "End Time", "Duration", "Workflow", 
                    "Processed", "Total Items", "Failed", "Skipped", "Status"
                ]
                self.append_to_google_sheet(
                    log_config['spreadsheet_id'], 
                    log_config['sheet_range'], 
                    [header_row]
                )
            
            self.append_to_google_sheet(
                log_config['spreadsheet_id'],
                log_config['sheet_range'],
                [log_row]
            )
            
            self.log(f"[WORKFLOW LOG] Logged workflow: {workflow_name}")
            
        except Exception as e:
            self.log(f"[ERROR] Failed to log workflow: {str(e)}")
    
    def run_combined_workflow(self, progress_callback=None, status_callback=None):
        """Run both workflows in sequence"""
        try:
            overall_start = datetime.now(timezone.utc)
            combined_stats = {}
            
            config = self.get_config()
            
            # Workflow 1: Mail to Drive
            if status_callback:
                status_callback("Step 1/2: Starting Mail to Drive workflow...")
            
            mail_stats = self.process_mail_to_drive_workflow(
                config['mail'], 
                progress_callback=progress_callback,
                status_callback=status_callback
            )
            mail_end = datetime.now(timezone.utc)
            
            if mail_stats['success']:
                self.log_workflow_to_sheet("Mail to Drive", overall_start, mail_end, mail_stats)
                combined_stats['mail'] = mail_stats
            
            # Small delay between workflows
            time.sleep(2)
            
            # Workflow 2: Cheque Payments
            if status_callback:
                status_callback("Step 2/2: Starting Cheque Payments workflow...")
            
            sheet_stats = self.process_cheque_payments_workflow(
                config['sheet'], 
                progress_callback=progress_callback,
                status_callback=status_callback,
                skip_existing=True
            )
            sheet_end = datetime.now(timezone.utc)
            
            sheet_stats_for_log = {
                'processed_pdfs': sheet_stats['processed_pdfs'],
                'rows_added': sheet_stats['rows_added'],
                'failed_pdfs': sheet_stats['failed_pdfs'],
                'skipped_pdfs': sheet_stats['skipped_pdfs'],
                'success': sheet_stats['processed_pdfs'] > 0
            }
            self.log_workflow_to_sheet("Cheque Payments", mail_end, sheet_end, sheet_stats_for_log)
            combined_stats['sheet'] = sheet_stats
            
            overall_end = datetime.now(timezone.utc)
            total_duration = (overall_end - overall_start).total_seconds()
            
            self.log("[COMPLETE] Combined workflow completed!")
            self.log(f"Total Duration: {total_duration:.2f} seconds")
            self.log(f"Mail to Drive: {mail_stats['processed']} emails, {mail_stats['total_attachments']} attachments")
            self.log(f"Cheque Payments: {sheet_stats['processed_pdfs']} PDFs processed, {sheet_stats['rows_added']} rows added")
            
            if status_callback:
                status_callback(f"Combined workflow completed! Total duration: {total_duration:.2f} seconds")
            
            return {
                'success': True,
                'mail_stats': mail_stats,
                'sheet_stats': sheet_stats,
                'total_duration': total_duration
            }
            
        except Exception as e:
            self.log(f"[ERROR] Combined workflow failed: {str(e)}", "ERROR")
            return {'success': False, 'error': str(e)}

def main():
    """Main Streamlit application"""
    st.title("💰 Instamart Cheque Payment Parser")
    st.markdown("### Extract cheque payment data from PDFs and log to Google Sheets")
    
    # Initialize parser instance in session state
    if 'parser' not in st.session_state:
        st.session_state.parser = ChequePaymentParser()
    
    # Initialize workflow running state
    if 'workflow_running' not in st.session_state:
        st.session_state.workflow_running = False
    
    parser = st.session_state.parser
    config = parser.get_config()
    
    # Sidebar configuration
    st.sidebar.header("Configuration")
    
    # Authentication section
    st.sidebar.subheader("🔐 Authentication")
    auth_status = st.sidebar.empty()
    
    if not parser.gmail_service or not parser.drive_service:
        if st.sidebar.button("🚀 Authenticate with Google", type="primary"):
            progress_bar = st.sidebar.progress(0)
            status_text = st.sidebar.empty()
            
            success = parser.authenticate_from_secrets(progress_bar, status_text)
            if success:
                auth_status.success("✅ Authenticated successfully!")
                st.sidebar.success("Ready to process workflows!")
            else:
                auth_status.error("❌ Authentication failed")
            
            progress_bar.empty()
            status_text.empty()
    else:
        auth_status.success("✅ Already authenticated")
        
        # Clear authentication button
        if st.sidebar.button("🔄 Re-authenticate"):
            if 'oauth_token' in st.session_state:
                del st.session_state.oauth_token
            st.session_state.parser = ChequePaymentParser()
            st.rerun()
    
    # Main tabs
    tab1, tab2, tab3, tab4, tab5 = st.tabs(["📧 Mail to Drive", "📄 Cheque Payments", "🔗 Combined Workflow", "⚙️ Configuration", "📋 Logs & Status"])
    
    # Tab 1: Mail to Drive Workflow
    with tab1:
        st.header("📧 Mail to Drive Processor")
        st.markdown("Download attachments from Gmail and organize them in Google Drive")
        
        if not parser.gmail_service or not parser.drive_service:
            st.warning("⚠️ Please authenticate first using the sidebar")
        else:
            col1, col2 = st.columns(2)
            
            with col1:
                st.subheader("Configuration")
                mail_sender = st.text_input("Sender Email", value=config['mail']['sender'], key="mail_sender")
                mail_search_term = st.text_input("Search Keywords", value=config['mail']['search_term'], key="mail_search_term")
                mail_drive_folder = st.text_input("Google Drive Folder ID", value=config['mail']['gdrive_folder_id'], key="mail_drive_folder")
                mail_attachment_filter = st.text_input("Attachment Filter", value=config['mail']['attachment_filter'], key="mail_attachment_filter")
                
                st.subheader("Search Parameters")
                mail_days_back = st.number_input(
                    "Days to search back", 
                    min_value=1, 
                    max_value=365, 
                    value=config['mail']['days_back'],
                    help="How many days back to search",
                    key="mail_days_back"
                )
                mail_max_results = st.number_input(
                    "Maximum emails to process", 
                    min_value=1, 
                    max_value=5000, 
                    value=config['mail']['max_results'],
                    help="Maximum number of emails to process",
                    key="mail_max_results"
                )
            
            with col2:
                st.subheader("Description")
                st.info("💡 **How it works:**\n"
                       "1. Searches Gmail for emails with attachments\n"
                       "2. Creates organized folder structure in Drive\n"
                       "3. Downloads and saves attachments by type\n"
                       "4. Avoids duplicates automatically\n\n"
                       "🔍 **Searching for:** Emails from specific sender with cheque payment PDFs")
            
            # Mail workflow execution
            if st.button("🚀 Start Mail to Drive Workflow", type="primary", disabled=st.session_state.workflow_running, key="start_mail_workflow"):
                if st.session_state.workflow_running:
                    st.warning("Another workflow is currently running. Please wait for it to complete.")
                else:
                    st.session_state.workflow_running = True
                    
                    try:
                        mail_config = {
                            'sender': mail_sender,
                            'search_term': mail_search_term,
                            'days_back': mail_days_back,
                            'max_results': mail_max_results,
                            'gdrive_folder_id': mail_drive_folder,
                            'attachment_filter': mail_attachment_filter
                        }
                        
                        progress_container = st.container()
                        with progress_container:
                            st.subheader("📊 Processing Status")
                            progress_bar = st.progress(0)
                            status_text = st.empty()
                            
                            def update_progress(value):
                                progress_bar.progress(value)
                            
                            def update_status(message):
                                status_text.text(message)
                            
                            result = parser.process_mail_to_drive_workflow(
                                mail_config, 
                                progress_callback=update_progress,
                                status_callback=update_status
                            )
                            
                            if result['success']:
                                st.success(f"✅ Mail to Drive workflow completed successfully! Processed {result['total_attachments']} attachments.")
                            else:
                                st.error("❌ Mail to Drive workflow failed. Check logs for details.")
                    
                    finally:
                        st.session_state.workflow_running = False
    
    # Tab 2: Cheque Payments Workflow
    with tab2:
        st.header("📄 Cheque Payments Processor")
        st.markdown("Extract cheque payment data from PDFs using LlamaParse and save to Google Sheets")
        
        if not LLAMA_AVAILABLE:
            st.error("❌ LlamaParse not available. Please install: `pip install llama-cloud-services`")
        elif not parser.drive_service or not parser.sheets_service:
            st.warning("⚠️ Please authenticate first using the sidebar")
        else:
            col1, col2 = st.columns(2)
            
            with col1:
                st.subheader("Configuration")
                sheet_api_key = st.text_input("LlamaParse API Key", value="***HIDDEN***", disabled=True, key="sheet_api_key")
                sheet_agent_name = st.text_input("LlamaParse Agent Name", value=config['sheet']['llama_agent'], key="sheet_agent_name")
                sheet_drive_folder = st.text_input("PDF Source Folder ID", value=config['sheet']['drive_folder_id'], key="sheet_drive_folder")
                sheet_spreadsheet_id = st.text_input("Google Sheets Spreadsheet ID", value=config['sheet']['spreadsheet_id'], key="sheet_spreadsheet_id")
                sheet_range = st.text_input("Sheet Range", value=config['sheet']['sheet_range'], key="sheet_sheet_range")
                
                st.subheader("Processing Parameters")
                sheet_days_back = st.number_input(
                    "Process PDFs from last N days", 
                    min_value=1, 
                    max_value=365, 
                    value=config['sheet']['days_back'],
                    help="Only process PDFs created in the last N days",
                    key="sheet_days_back"
                )
                sheet_max_files = st.number_input(
                    "Maximum PDFs to process", 
                    min_value=1, 
                    max_value=1000, 
                    value=config['sheet']['max_files'],
                    help="Maximum number of PDFs to process",
                    key="sheet_max_files"
                )
                sheet_skip_existing = st.checkbox("Skip already processed files", value=True, key="sheet_skip_existing")
            
            with col2:
                st.subheader("Description")
                st.info("💡 **How it works:**\n"
                       "1. Finds cheque payment PDFs in specified Drive folder\n"
                       "2. Processes each PDF with LlamaParse using 'Ratna' agent\n"
                       "3. Extracts cheque number, date, and invoice details\n"
                       "4. Appends structured data to Google Sheets")
            
            # Sheet workflow execution
            if st.button("🚀 Start Cheque Payments Workflow", type="primary", disabled=st.session_state.workflow_running, key="start_sheet_workflow"):
                if st.session_state.workflow_running:
                    st.warning("Another workflow is currently running. Please wait for it to complete.")
                else:
                    st.session_state.workflow_running = True
                    
                    try:
                        sheet_config = {
                            'llama_api_key': config['sheet']['llama_api_key'],
                            'llama_agent': sheet_agent_name,
                            'drive_folder_id': sheet_drive_folder,
                            'spreadsheet_id': sheet_spreadsheet_id,
                            'sheet_range': sheet_range,
                            'days_back': sheet_days_back,
                            'max_files': sheet_max_files
                        }
                        
                        progress_container = st.container()
                        with progress_container:
                            st.subheader("📊 Processing Status")
                            progress_bar = st.progress(0)
                            status_text = st.empty()
                            
                            def update_progress(value):
                                progress_bar.progress(value)
                            
                            def update_status(message):
                                status_text.text(message)
                            
                            result = parser.process_cheque_payments_workflow(
                                sheet_config, 
                                progress_callback=update_progress,
                                status_callback=update_status,
                                skip_existing=sheet_skip_existing
                            )
                            
                            if result['total_pdfs'] > 0:
                                st.success(f"✅ Cheque Payments workflow completed successfully! Processed {result['processed_pdfs']} PDFs, added {result['rows_added']} rows.")
                            else:
                                st.info("No PDFs processed.")
                    
                    finally:
                        st.session_state.workflow_running = False
    
    # Tab 3: Combined Workflow
    with tab3:
        st.header("🔗 Combined Workflow")
        st.markdown("Run both Mail to Drive and Cheque Payments workflows sequentially")
        
        if not parser.gmail_service or not parser.drive_service or not parser.sheets_service:
            st.warning("⚠️ Please authenticate first using the sidebar")
        elif not LLAMA_AVAILABLE:
            st.error("❌ LlamaParse not available. Please install: `pip install llama-cloud-services`")
        else:
            col1, col2 = st.columns(2)
            
            with col1:
                st.subheader("Workflow Parameters")
                st.info("This will run both workflows in sequence:\n"
                       "1. First: Mail to Drive (download new PDFs)\n"
                       "2. Then: Cheque Payments (process new PDFs)\n\n"
                       "Note: Uses current configuration from other tabs")
            
            with col2:
                st.subheader("Description")
                st.info("💡 **How it works:**\n"
                       "1. Run Mail to Drive first to download new cheque PDFs\n"
                       "2. Check existing processed PDFs in sheet\n"
                       "3. Run Cheque Payments only on new files\n"
                       "4. Show combined summary\n\n"
                       "⏱️ **Expected duration:** 1-5 minutes depending on number of PDFs")
            
            # Combined workflow execution
            if st.button("🚀 Start Combined Workflow", type="primary", disabled=st.session_state.workflow_running, key="start_combined_workflow"):
                if st.session_state.workflow_running:
                    st.warning("Another workflow is currently running. Please wait for it to complete.")
                else:
                    st.session_state.workflow_running = True
                    
                    try:
                        progress_container = st.container()
                        with progress_container:
                            st.subheader("📊 Processing Status")
                            progress_bar = st.progress(0)
                            status_text = st.empty()
                            
                            def update_progress(value):
                                progress_bar.progress(value)
                            
                            def update_status(message):
                                status_text.text(message)
                            
                            result = parser.run_combined_workflow(
                                progress_callback=update_progress,
                                status_callback=update_status
                            )
                            
                            if result['success']:
                                mail_stats = result.get('mail_stats', {})
                                sheet_stats = result.get('sheet_stats', {})
                                duration = result.get('total_duration', 0)
                                
                                st.success(f"✅ Combined workflow completed successfully!")
                                st.info(f"**Summary:**\n"
                                       f"- Mail to Drive: Processed {mail_stats.get('processed', 0)} emails, {mail_stats.get('total_attachments', 0)} attachments\n"
                                       f"- Cheque Payments: Processed {sheet_stats.get('processed_pdfs', 0)} PDFs, added {sheet_stats.get('rows_added', 0)} rows\n"
                                       f"- Total duration: {duration:.2f} seconds")
                            else:
                                st.error(f"❌ Combined workflow failed: {result.get('error', 'Unknown error')}")
                    
                    finally:
                        st.session_state.workflow_running = False
    
    # Tab 4: Configuration
    with tab4:
        st.header("⚙️ Configuration Settings")
        st.markdown("Update all configuration settings in one place")
        
        if not parser.gmail_service or not parser.drive_service:
            st.warning("⚠️ Please authenticate first using the sidebar")
        else:
            col1, col2 = st.columns(2)
            
            with col1:
                st.subheader("Mail to Drive Configuration")
                mail_sender_config = st.text_input("Sender Email", value=config['mail']['sender'], key="config_mail_sender")
                mail_search_term_config = st.text_input("Search Keywords", value=config['mail']['search_term'], key="config_mail_search_term")
                mail_drive_folder_config = st.text_input("Google Drive Folder ID", value=config['mail']['gdrive_folder_id'], key="config_mail_drive_folder")
                mail_attachment_filter_config = st.text_input("Attachment Filter", value=config['mail']['attachment_filter'], key="config_mail_attachment_filter")
                mail_days_back_config = st.number_input("Days Back", min_value=1, max_value=365, value=config['mail']['days_back'], key="config_mail_days_back")
                mail_max_results_config = st.number_input("Max Results", min_value=1, max_value=5000, value=config['mail']['max_results'], key="config_mail_max_results")
            
            with col2:
                st.subheader("Cheque Payments Configuration")
                sheet_api_key_config = st.text_input("LlamaParse API Key", value=config['sheet']['llama_api_key'], type="password", key="config_sheet_api_key")
                sheet_agent_name_config = st.text_input("LlamaParse Agent Name", value=config['sheet']['llama_agent'], key="config_sheet_agent_name")
                sheet_drive_folder_config = st.text_input("PDF Source Folder ID", value=config['sheet']['drive_folder_id'], key="config_sheet_drive_folder")
                sheet_spreadsheet_id_config = st.text_input("Google Sheets Spreadsheet ID", value=config['sheet']['spreadsheet_id'], key="config_sheet_spreadsheet_id")
                sheet_range_config = st.text_input("Sheet Range", value=config['sheet']['sheet_range'], key="config_sheet_range")
                sheet_days_back_config = st.number_input("Days Back for PDFs", min_value=1, max_value=365, value=config['sheet']['days_back'], key="config_sheet_days_back")
                sheet_max_files_config = st.number_input("Max PDFs to Process", min_value=1, max_value=1000, value=config['sheet']['max_files'], key="config_sheet_max_files")
                
                st.subheader("Workflow Log Configuration")
                log_spreadsheet_id = st.text_input("Log Spreadsheet ID", value=config['workflow_log']['spreadsheet_id'], key="config_log_spreadsheet_id")
                log_sheet_range = st.text_input("Log Sheet Range", value=config['workflow_log']['sheet_range'], key="config_log_sheet_range")
            
            # Update configuration button
            if st.button("💾 Save Configuration", type="primary"):
                new_config = {
                    'mail': {
                        'sender': mail_sender_config,
                        'search_term': mail_search_term_config,
                        'gdrive_folder_id': mail_drive_folder_config,
                        'attachment_filter': mail_attachment_filter_config,
                        'days_back': mail_days_back_config,
                        'max_results': mail_max_results_config
                    },
                    'sheet': {
                        'llama_api_key': sheet_api_key_config,
                        'llama_agent': sheet_agent_name_config,
                        'drive_folder_id': sheet_drive_folder_config,
                        'spreadsheet_id': sheet_spreadsheet_id_config,
                        'sheet_range': sheet_range_config,
                        'days_back': sheet_days_back_config,
                        'max_files': sheet_max_files_config
                    },
                    'workflow_log': {
                        'spreadsheet_id': log_spreadsheet_id,
                        'sheet_range': log_sheet_range
                    }
                }
                parser.update_config(new_config)
                st.success("✅ Configuration saved successfully!")
                st.rerun()
            
            st.divider()
            
            # Configuration status
            st.subheader("🔧 Current Configuration Status")
            status_cols = st.columns(3)
            
            with status_cols[0]:
                st.metric("Mail Sender", config['mail']['sender'][:20] + "..." if len(config['mail']['sender']) > 20 else config['mail']['sender'])
                st.metric("Search Term", config['mail']['search_term'][:20] + "..." if len(config['mail']['search_term']) > 20 else config['mail']['search_term'])
            
            with status_cols[1]:
                st.metric("Llama Agent", config['sheet']['llama_agent'])
                st.metric("Drive Folder", "Configured" if config['sheet']['drive_folder_id'] else "Not Set")
            
            with status_cols[2]:
                st.metric("Spreadsheet", "Configured" if config['sheet']['spreadsheet_id'] else "Not Set")
                st.metric("Log Sheet", "Configured" if config['workflow_log']['spreadsheet_id'] else "Not Set")
    
    # Tab 5: Logs and Status
    with tab5:
        st.header("📋 System Logs & Status")
        
        col1, col2, col3 = st.columns(3)
        with col1:
            if st.button("🔄 Refresh Logs", key="refresh_logs"):
                st.rerun()
        with col2:
            if st.button("🗑️ Clear Logs", key="clear_logs"):
                parser.clear_logs()
                st.success("Logs cleared!")
                st.rerun()
        with col3:
            if st.checkbox("Auto-refresh (5s)", value=False, key="auto_refresh_logs"):
                time.sleep(5)
                st.rerun()
        
        # Display logs
        logs = parser.get_logs()
        
        if logs:
            st.subheader(f"Recent Activity ({len(logs)} entries)")
            
            # Show logs in reverse chronological order (newest first)
            for log_entry in reversed(logs[-50:]):  # Show last 50 logs
                timestamp = log_entry['timestamp']
                level = log_entry['level']
                message = log_entry['message']
                
                # Color coding based on log level
                if level == "ERROR":
                    st.error(f"🔴 **{timestamp}** - {message}")
                elif level == "WARNING":
                    st.warning(f"🟡 **{timestamp}** - {message}")
                elif level == "SUCCESS":
                    st.success(f"🟢 **{timestamp}** - {message}")
                elif level == "DEBUG":
                    st.text(f"⚫ **{timestamp}** - {message}")
                else:  # INFO
                    st.info(f"ℹ️ **{timestamp}** - {message}")
        else:
            st.info("No logs available. Start a workflow to see activity logs here.")
        
        # System status
        st.subheader("🔧 System Status")
        status_cols = st.columns(4)
        
        with status_cols[0]:
            st.metric("Authentication Status", 
                     "✅ Connected" if parser.gmail_service else "❌ Not Connected")
            st.metric("Gmail Service", 
                     "✅ Available" if parser.gmail_service else "❌ Not Available")
        
        with status_cols[1]:
            st.metric("Drive Service", 
                     "✅ Available" if parser.drive_service else "❌ Not Available")
            st.metric("Sheets Service", 
                     "✅ Available" if parser.sheets_service else "❌ Not Available")
        
        with status_cols[2]:
            st.metric("LlamaParse", 
                     "✅ Available" if LLAMA_AVAILABLE else "❌ Not Installed")
            st.metric("Workflow Status", 
                     "🟡 Running" if st.session_state.workflow_running else "🟢 Idle")
        
        with status_cols[3]:
            st.metric("Total Logs", len(logs))
            st.metric("Config Status", 
                     "✅ Saved" if st.session_state.get('config') else "❌ Not Saved")


# Run the application
if __name__ == "__main__":
    main()