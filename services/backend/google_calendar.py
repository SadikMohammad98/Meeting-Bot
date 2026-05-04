import datetime
import logging
from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

logger = logging.getLogger("calendar")

class CalendarService:
    """
    Handles interactions with the Google Calendar API.
    Extracts Google Meet links from conferenceData or event locations.
    """
    def __init__(self, credentials_dict):
        try:
            self.creds = Credentials.from_authorized_user_info(credentials_dict)
            
            # Refresh immediately if needed before building the service
            if self.creds and self.creds.expired and self.creds.refresh_token:
                logger.info("Refreshing expired Google OAuth token in constructor...")
                self.creds.refresh(Request())
            
            self.service = build('calendar', 'v3', credentials=self.creds, static_discovery=False)
        except Exception as e:
            logger.error(f"Initialization error: {str(e)}")
            self.service = None

    def get_updated_creds(self):
        """Returns the current credentials as a dict if they were refreshed."""
        if self.creds:
            return {
                'token': self.creds.token,
                'refresh_token': self.creds.refresh_token,
                'token_uri': self.creds.token_uri,
                'client_id': self.creds.client_id,
                'client_secret': self.creds.client_secret,
                'scopes': self.creds.scopes
            }
        return None

    def get_upcoming_meetings(self, lookahead_minutes=5):
        """
        Fetches events from all accessible calendars within the time window.
        """
        try:
            now = datetime.datetime.utcnow()
            # Look back 60 minutes to catch ongoing meetings
            time_min = (now - datetime.timedelta(minutes=60)).isoformat() + 'Z'
            # Look ahead 5 minutes
            time_max = (now + datetime.timedelta(minutes=lookahead_minutes)).isoformat() + 'Z'

            # 1. Get all calendars the user has access to
            calendar_list = self.service.calendarList().list().execute()
            calendars = calendar_list.get('items', [])
            logger.info(f"Searching across {len(calendars)} calendars:")
            for c in calendars:
                logger.info(f" - Calendar: {c.get('summary')} (ID: {c.get('id')})")

            all_events = []
            for calendar in calendars:
                cal_id = calendar.get('id')
                cal_name = calendar.get('summary')
                
                events_result = self.service.events().list(
                    calendarId=cal_id,
                    timeMin=time_min,
                    timeMax=time_max,
                    singleEvents=True,
                    orderBy='startTime'
                ).execute()
                
                events = events_result.get('items', [])
                if events:
                    logger.info(f"Found {len(events)} events in calendar '{cal_name}'")
                    all_events.extend(events)
            
            logger.info(f"Fetched {len(all_events)} total events from all calendars")
            
            for e in all_events:
                logger.info(f"DEBUG: Found event: '{e.get('summary')}' at {e.get('start', {}).get('dateTime')}")

            meet_links = []
            for event in all_events:
                summary = event.get('summary', 'No Title')
                event_id = event.get('id')
                
                # Extraction Logic 1: Official Conference Data
                meet_link = None
                conf_data = event.get('conferenceData', {})
                entry_points = conf_data.get('entryPoints', [])
                
                for entry in entry_points:
                    if entry.get('entryPointType') == 'video' and 'meet.google.com' in entry.get('uri', ''):
                        meet_link = entry.get('uri')
                        break
                
                # Extraction Logic 2: Location Fallback
                if not meet_link:
                    location = event.get('location', '')
                    if 'meet.google.com' in location:
                        meet_link = location
                
                # Extraction Logic 3: Description Fallback
                if not meet_link:
                    description = event.get('description', '')
                    if 'meet.google.com/' in description:
                        # Extract the URL from text
                        import re
                        match = re.search(r'https://meet\.google\.com/[a-z-]+', description)
                        if match:
                            meet_link = match.group(0)

                if meet_link:
                    logger.info(f"Meet link detected for event '{summary}': {meet_link}")
                    meet_links.append({
                        "id": event_id,
                        "summary": summary,
                        "url": meet_link
                    })
            
            return meet_links

        except Exception as e:
            logger.error(f"Failed to poll Google Calendar: {str(e)}")
            return []
