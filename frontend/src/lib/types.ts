export type VideoStyle = "realistic" | "animation";

export interface StoryConceptResponse {
  concept: string;
  premise: string;
  mood: string;
  location_hint: string;
  director_notes: string;
  inspired_by: string[];
  sources_used: string[];
  error: string;
}

export interface TrendResearchResponse {
  topic: string;
  context: string;
  summary: string;
  sources: string[];
  error: string;
}

export interface GeneratedStory {
  title: string;
  premise: string;
  concept: string;
  director_notes: string;
  mood: string;
  location_hint: string;
  themes: string[];
  character_description: string;
  error: string;
}

export interface TrendToVideoResponse {
  job_id: string;
  concept: string;
  story_title: string;
  message: string;
  error: string;
}

export interface AutoModeState {
  enabled: boolean;
  interval_minutes: number;
  max_videos_per_run: number;
  status: string;
  last_run_at: string | null;
  next_run_at: string | null;
  runs_completed: number;
  current_job_ids: string[];
  logs: string[];
}

export interface TrendCluster {
  cluster_id: string;
  canonical_topic: string;
  aliases: string[];
  source_coverage: string[];
  region: string;
  momentum: number;
  composite_score: number;
  video_adaptability_score: number;
  recommended_genres: string[];
  /** ISO datetime from API for recency sorting */
  recency?: string;
}

export interface ResearchResult {
  request_id: string;
  total_sources_queried: number;
  total_raw_trends: number;
  total_clusters: number;
  top_clusters: TrendCluster[];
  processing_time_seconds: number;
}

export interface ConceptScores {
  hook_strength: number;
  emotional_resonance: number;
  originality: number;
  trend_relevance: number;
  story_coherence: number;
  visual_potential: number;
  video_fit: number;
  short_form_appeal: number;
  production_complexity: number;
}

export interface ConceptCandidate {
  concept_id: string;
  title: string;
  logline: string;
  hook: string;
  genre: string[];
  themes: string[];
  tone: string;
  setting: string;
  visual_style: string;
  story_outline: string;
  scores: ConceptScores;
}

export interface RoleEvaluation {
  role: string;
  reasoning: string;
  strengths: string[];
  weaknesses: string[];
  overall_score: number;
}

export interface StoryEvaluationReport {
  concept_id: string;
  evaluations: RoleEvaluation[];
  final_scores: ConceptScores;
  selected: boolean;
  selection_reasoning: string;
}

export interface StoryCommitteeResult {
  request_id: string;
  mode: string;
  concepts: ConceptCandidate[];
  selected_concept: ConceptCandidate | null;
  selection_reasoning: string;
  processing_time_seconds: number;
  evaluations?: StoryEvaluationReport[];
}

export interface JobStageResult {
  stage: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  duration_seconds?: number;
  inputs?: Record<string, unknown>;
  outputs?: Record<string, unknown>;
  metrics?: Record<string, number>;
  error?: string | null;
  logs?: string[];
}

export interface JobDetail {
  job_id: string;
  job_type: string;
  project_id: string | null;
  parent_job_id?: string | null;
  status: string;
  current_stage: string;
  progress: number;
  parameters: Record<string, unknown>;
  result: Record<string, unknown>;
  stages: JobStageResult[];
  error: string | null;
  retry_count: number;
  max_retries?: number;
  tags?: string[];
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  updated_at?: string;
}

export interface LoRAEntry {
  lora_id: string;
  name: string;
  filename: string;
  path: string;
  model_family: string;
  trigger_words: string[];
  default_strength: number;
  tags: string[];
  trained_locally?: boolean;
  description?: string;
  compatibility_notes?: string;
  training_job_id?: string | null;
  metadata?: Record<string, unknown>;
  created_at?: string;
}

export interface CharacterCard {
  character_id: string;
  name: string;
  description: string;
  age_range?: string;
  gender_presentation?: string;
  hairstyle?: string;
  eye_color?: string;
  default_outfits?: { name: string; description?: string; tags?: string[] }[];
  alternate_outfits?: { name: string; description?: string; tags?: string[] }[];
  personality_tags?: string[];
  expression_pack?: { name: string; description?: string; prompt_tags?: string[] }[];
  pose_pack?: { name: string; description?: string; prompt_tags?: string[] }[];
  voice_id?: string;
  default_voice_style?: string;
  is_builtin?: boolean;
  builtin_slug?: string;
  source_type?: string;
  registry_tags?: string[];
  images: {
    path: string;
    tags: string[];
    label?: string;
    role?: string;
    view?: string;
    costume?: string;
    expression?: string;
    ltx_anchor?: boolean;
  }[];
  lora_id: string | null;
  training_status?: string;
  training_job_id?: string | null;
  ready_for_mentions?: boolean;
  mention_handle?: string;
}

export interface CharacterMention {
  character_id: string;
  name: string;
  description: string;
  mention_handle: string;
  mention_token: string;
  ready_for_mentions: boolean;
  training_status: string;
  is_builtin: boolean;
  avatar_path?: string;
}

export interface StylePack {
  pack_id: string;
  name: string;
  description: string;
  images: { path: string; description?: string; weight?: number }[];
  style_descriptors: string[];
  prompt_prefix?: string;
  prompt_suffix?: string;
  negative_prompt_additions?: string;
  lora_ids?: string[];
  metadata?: Record<string, unknown>;
  created_at?: string;
}

export interface PlanningProject {
  project_id: string;
  title: string;
  status: string;
  output_format: string;
  total_scenes: number;
  total_shots: number;
  total_duration?: number;
  created_at: string;
  updated_at: string;
}

export type NavItem = {
  label: string;
  href: string;
  icon: string;
};

export type ResearchPayload = {
  query: string;
  expanded_queries?: string[];
  total_sources: number;
  summary: string;
  sources: { title: string; url: string; score: number }[];
};

export type SceneRow = {
  id: string;
  title: string;
  description: string;
};

export type ShotRow = {
  id: string;
  scene_id: string;
  sequence_index: number;
  prompt: string;
  camera_language: string;
  motion_guidance: string;
  duration_seconds: number;
  status: string;
  video_path: string | null;
};

export type ProjectPayload = {
  id: string;
  title: string;
  concept_id: string | null;
  status: string;
  output_format: string;
  logline?: string;
  synopsis?: string;
  created_at: string;
  updated_at: string;
};

export type ReportPayload = {
  report_id: string;
  report_type: string;
  json_data: Record<string, unknown>;
  markdown: string;
  html: string;
};

export type SettingsPayload = {
  app_name: string;
  debug: boolean;
  log_level: string;
  performance_profile: string;
  [key: string]: unknown;
};

export type WangpStats = {
  healthy: boolean;
  [key: string]: unknown;
};

// ---------------------------------------------------------------------------
// Asset Registry types
// ---------------------------------------------------------------------------

export type BackgroundVariant = {
  key: string;
  plate_path: string;
  description: string;
};

export type BackgroundAsset = {
  background_id: string;
  name: string;
  description: string;
  plate_path: string;
  variants: BackgroundVariant[];
  fallback_prompt: string;
  camera_safe_zones: Record<string, number>[];
  tags: string[];
  created_at: string;
  metadata: Record<string, unknown>;
};

export type BackgroundCreate = {
  name: string;
  description?: string;
  plate_path?: string;
  fallback_prompt?: string;
  camera_safe_zones?: Record<string, number>[];
  tags?: string[];
  metadata?: Record<string, unknown>;
};

export type VoiceAsset = {
  voice_id: string;
  name: string;
  character_id: string;
  source_wav: string;
  alternate_wavs: string[];
  language: string;
  emotional_range_notes: string;
  tts_backend: string;
  approved: boolean;
  model_preferences: Record<string, unknown>;
  normalization: Record<string, unknown>;
  quality_score: number;
  notes: string;
  created_at: string;
  metadata: Record<string, unknown>;
};

export type VoiceCreate = {
  name: string;
  character_id?: string;
  source_wav?: string;
  alternate_wavs?: string[];
  language?: string;
  emotional_range_notes?: string;
  tts_backend?: string;
  approved?: boolean;
  model_preferences?: Record<string, unknown>;
  normalization?: Record<string, unknown>;
  quality_score?: number;
  notes?: string;
  metadata?: Record<string, unknown>;
};

export type PropAsset = {
  prop_id: string;
  name: string;
  description: string;
  image_path: string;
  prompt_fragment: string;
  tags: string[];
  created_at: string;
  metadata: Record<string, unknown>;
};

export type PropCreate = {
  name: string;
  description?: string;
  image_path?: string;
  prompt_fragment?: string;
  tags?: string[];
  metadata?: Record<string, unknown>;
};

export type AssetToken = {
  token_type: "char" | "bg" | "voice" | "outfit" | "expr" | "prop";
  raw: string;
  asset_id: string;
  variant: string;
  position: number;
};

export type ParseResult = {
  tokens: AssetToken[];
  cleaned_text: string;
  errors: string[];
};

export type ValidationIssue = {
  severity: "error" | "warning";
  asset_type: string;
  asset_id: string;
  asset_name: string;
  issue: string;
};

export type TokenResolveResult = {
  suggested_model_route: string;
  image_refs: string[];
  lora_refs: Record<string, unknown>[];
  voice_refs: Record<string, string>[];
  prompt_fragments: string[];
  speaker_map: Record<number, string>;
  characters: {
    character_id: string;
    name: string;
    ref_count: number;
    outfit: string | null;
    expression: string | null;
    has_lora: boolean;
  }[];
  background: {
    background_id: string;
    name: string;
    plate_path: string;
    variant_used: string;
  } | null;
  warnings: string[];
  unresolved: string[];
  fallback_choices: Record<string, string>;
};

export interface ProjectSummary {
  job_id: string;
  scene_slug: string;
  created_at: string;
  folder_name: string;
  status: string;
  clips_count: number;
  total_seconds: number;
  has_final_video: boolean;
  final_video_url: string | null;
  thumbnail_url: string | null;
  output_dir: string;
}

export interface ProjectClip {
  clip_id: string;
  url: string;
  filename: string;
  prompt?: string;
  duration?: number;
}

export interface ProjectDetail {
  job_id: string;
  scene_slug: string;
  folder_name: string;
  output_dir: string;
  scene_bible: Record<string, unknown> | null;
  clip_plan: unknown;
  scene_input: Record<string, unknown> | null;
  shot_plans: unknown;
  stills: string[];
  clips: ProjectClip[];
  audio_outputs: string[];
  final_video_url: string | null;
  has_audio: boolean;
  has_final_video: boolean;
  manifest: Record<string, unknown>;
}
