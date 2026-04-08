from enum import Enum


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_BACKEND = "waiting_for_backend"
    RETRYING = "retrying"
    FAILED = "failed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    PARTIALLY_COMPLETED = "partially_completed"
    AWAITING_REVIEW = "awaiting_review"


class JobStage(str, Enum):
    TREND_COLLECTION = "trend_collection"
    TREND_ENRICHMENT = "trend_enrichment"
    IDEA_GENERATION = "idea_generation"
    STORY_JUDGING = "story_judging"
    CONCEPT_SELECTION = "concept_selection"
    PROJECT_PLANNING = "project_planning"
    SCENE_PLANNING = "scene_planning"
    SCENE_EXPANSION = "scene_expansion"
    CHARACTER_GENERATION = "character_generation"
    ACTION_PLANNING = "action_planning"
    DIALOGUE_PLANNING = "dialogue_planning"
    PROMPT_COMPILATION = "prompt_compilation"
    STILL_GENERATION = "still_generation"
    STILL_VERIFICATION = "still_verification"
    COMPOSITE_GENERATION = "composite_generation"
    COMPOSITE_VERIFICATION = "composite_verification"
    VIDEO_GENERATION = "video_generation"
    VIDEO_VERIFICATION = "video_verification"
    FRAME_EXTRACTION = "frame_extraction"
    CONTINUITY_UPDATE = "continuity_update"
    AUDIO_GENERATION = "audio_generation"
    SUBTITLE_GENERATION = "subtitle_generation"
    MUXING = "muxing"
    QC = "qc"
    FINALIZATION = "finalization"
    REPORTING = "reporting"
    LORA_TRAINING = "lora_training"


class ModelRole(str, Enum):
    WRITER = "writer"
    CRITIC = "critic"
    JUDGE = "judge"
    SUMMARIZER = "summarizer"
    PLANNER = "planner"
    METADATA = "metadata"


class StoryRole(str, Enum):
    RESEARCH_SYNTHESIZER = "research_synthesizer"
    CREATIVE_WRITER = "creative_writer"
    STORY_CRITIC = "story_critic"
    AUDIENCE_JUDGE = "audience_judge"
    FEASIBILITY_JUDGE = "feasibility_judge"
    FINAL_SELECTOR = "final_selector"


class VideoStyle(str, Enum):
    REALISTIC = "realistic"
    ANIMATION = "animation"


class LLMProviderType(str, Enum):
    # Active providers. To add a new one, append a value here and register it
    # in providers/llm/registry.py init_llm_registry().
    OLLAMA = "ollama"   # Local model via Ollama
    CODEX = "codex"     # ChatGPT subscription (codex-auth, no API key needed)


class TrendSourceType(str, Enum):
    GOOGLE_TRENDS = "google_trends"
    NEWS_API = "news_api"
    GDELT = "gdelt"
    YOUTUBE = "youtube"
    REDDIT = "reddit"


class PerformanceProfile(str, Enum):
    LOW_VRAM = "low_vram"
    BALANCED = "balanced"
    QUALITY = "quality"
    OVERNIGHT_MAX_QUALITY = "overnight_max_quality"
    REMOTE_ASSISTED = "remote_assisted"


class ContinuityMode(str, Enum):
    STRICT_LAST_FRAME_CHAIN = "strict_last_frame_chain"
    LAST_FRAME_PLUS_CHARACTER_REFS = "last_frame_plus_character_refs"
    LAST_FRAME_PLUS_STYLE_PACK = "last_frame_plus_style_pack"
    KEYFRAME_REFRESH_EVERY_N = "keyframe_refresh_every_n_segments"


class StoryGenerationMode(str, Enum):
    TREND_TO_STORY = "trend_to_story"
    USER_IDEA = "user_idea"
    HYBRID = "hybrid"
    FRANCHISE_SAFE_INSPIRATION = "franchise_safe_inspiration"


class ProjectOutputFormat(str, Enum):
    CLIP_10S = "clip_10s"
    SHORT_20S = "short_20s"
    NARRATED_SHORT_30S = "narrated_short_30s"
    MULTI_SHOT_SCENE = "multi_shot_scene"
    MINI_EPISODE = "mini_episode"
    LONG_FORM = "long_form"


class AssetType(str, Enum):
    CHARACTER_REF = "character_ref"
    STYLE_REF = "style_ref"
    LORA = "lora"
    ENVIRONMENT_REF = "environment_ref"
    BACKGROUND = "background"
    VOICE = "voice"
    PROP = "prop"


class AudioStrategy(str, Enum):
    NATIVE_AUDIO_VIDEO = "native_audio_video"
    SEPARATE_PIPELINE = "separate_pipeline"


class ReportType(str, Enum):
    RESEARCH = "research"
    CONCEPT_COMPARISON = "concept_comparison"
    STORY_EVALUATION = "story_evaluation"
    MORNING = "morning"
    ASSET_MANIFEST = "asset_manifest"
    RENDER_FAILURE = "render_failure"
    LORA_TRAINING = "lora_training"


class ReportFormat(str, Enum):
    JSON = "json"
    MARKDOWN = "markdown"
    HTML = "html"


class ShotType(str, Enum):
    ESTABLISHING = "establishing"
    MEDIUM_TWO_SHOT = "medium_two_shot"
    DIALOGUE_CLOSEUP = "dialogue_closeup"
    OVER_SHOULDER = "over_shoulder"
    REACTION = "reaction"
    INSERT = "insert"
    ACTION_WIDE = "action_wide"
    TRANSITION = "transition"
    EMOTIONAL_CLOSEUP = "emotional_closeup"
    TRACKING_RUN = "tracking_run"
    DRAMATIC_ZOOM = "dramatic_zoom"
    SPEED_LINE = "speed_line"
    PAN_ACROSS = "pan_across"
    AERIAL = "aerial"
    CHARACTER_INTRO = "character_intro"
    POWER_UP = "power_up"
    SILHOUETTE = "silhouette"


class QCCheckType(str, Enum):
    MISSING_FILE = "missing_file"
    CORRUPT_FILE = "corrupt_file"
    BAD_DIMENSIONS = "bad_dimensions"
    BLANK_IMAGE = "blank_image"
    BROKEN_VIDEO = "broken_video"
    BAD_DURATION = "bad_duration"
    FRAME_COUNT_ANOMALY = "frame_count_anomaly"
    LAST_FRAME_EXTRACTION_FAILED = "last_frame_extraction_failed"
    UNEXPECTED_SILENCE = "unexpected_silence"
    CONTINUITY_DRIFT = "continuity_drift"
    STORY_MISMATCH = "story_mismatch"
