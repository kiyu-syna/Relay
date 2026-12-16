from profile_automation.watchers.douyin_video import DouyinVideo


class UploadSkipped(RuntimeError):
    """The platform intentionally skipped this video and must not retry it."""


class UploadUnconfirmed(RuntimeError):
    """The publish action was sent, but the platform never confirmed completion."""


class UploadLimitReached(UploadUnconfirmed):
    """The platform refuses more uploads for now (daily limit); the video stays retryable."""


class DailyCapReached(UploadLimitReached):
    """The profile reached the daily video cap set for this platform; resume after midnight."""

    def __init__(self, message: str, resume_after_seconds: float):
        super().__init__(message)
        self.resume_after_seconds = float(resume_after_seconds)


class BaseUploader:
    def upload(self, video_path: str, video: DouyinVideo, profile: dict) -> bool:
        """
        Upload a video to the destination platform.
        
        Args:
            video_path: Local path to the downloaded MP4 file.
            video: DouyinVideo metadata object.
            profile: Profile configuration dict.
            
        Returns:
            bool: True if upload succeeds, False otherwise.
        """
        raise NotImplementedError


# An uploader that learns the URL of the post it just made stores it in its profile copy under this key;
# the publishing pipeline reads it after ``upload`` returns and saves it with the platform's result.
POST_URL_KEY = "_post_url"
# An uploader that returns False puts the reason here, so the queue can say why.
UPLOAD_ERROR_KEY = "_upload_error"
