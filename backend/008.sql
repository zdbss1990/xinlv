BEGIN IMMEDIATE;

CREATE TABLE users (
  id TEXT NOT NULL PRIMARY KEY,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
  session_epoch INTEGER NOT NULL DEFAULT 0 CHECK (session_epoch >= 0),
  reset_state TEXT NOT NULL DEFAULT 'idle' CHECK (reset_state IN ('idle', 'pending', 'unknown')),
  reset_operation_id TEXT,
  profile_seq INTEGER NOT NULL DEFAULT 0 CHECK (profile_seq >= 0),
  created_at INTEGER NOT NULL CHECK (created_at >= 0),
  CHECK ((reset_state = 'idle' AND reset_operation_id IS NULL)
      OR (reset_state <> 'idle' AND reset_operation_id IS NOT NULL))
);

CREATE TABLE user_identities (
  provider TEXT NOT NULL CHECK (length(provider) > 0),
  provider_subject TEXT NOT NULL CHECK (length(provider_subject) > 0),
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  email TEXT NOT NULL CHECK (length(email) > 0),
  email_lookup TEXT NOT NULL CHECK (length(email_lookup) > 0),
  verified_at INTEGER NOT NULL CHECK (verified_at >= 0),
  PRIMARY KEY (provider, provider_subject),
  UNIQUE (user_id, provider)
);
CREATE INDEX user_identities_email_idx ON user_identities(provider, email_lookup);

CREATE TABLE auth_sessions (
  token_digest TEXT NOT NULL PRIMARY KEY CHECK (length(token_digest) = 64),
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  session_epoch INTEGER NOT NULL CHECK (session_epoch >= 0),
  created_at INTEGER NOT NULL CHECK (created_at >= 0),
  expires_at INTEGER NOT NULL CHECK (expires_at > created_at),
  revoked_at INTEGER CHECK (revoked_at >= created_at)
);
CREATE INDEX auth_sessions_user_idx ON auth_sessions(user_id, revoked_at);
CREATE INDEX auth_sessions_expiry_idx ON auth_sessions(expires_at);

CREATE TABLE auth_recoveries (
  operation_id TEXT NOT NULL PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  state TEXT NOT NULL DEFAULT 'pending'
    CHECK (state IN ('pending', 'succeeded', 'failed', 'unknown')),
  started_at INTEGER NOT NULL CHECK (started_at >= 0),
  updated_at INTEGER NOT NULL CHECK (updated_at >= started_at)
);
CREATE INDEX auth_recoveries_user_state_idx ON auth_recoveries(user_id, state);

CREATE TABLE auth_settings (key TEXT NOT NULL PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE auth_request_limits (
  action TEXT NOT NULL
    CHECK (action IN ('register', 'email_resend', 'email_verify', 'login', 'password_forgot', 'password_reset', 'mail')),
  subject_digest TEXT NOT NULL CHECK (length(subject_digest) = 64),
  window_start INTEGER NOT NULL CHECK (window_start >= 0),
  attempt_count INTEGER NOT NULL DEFAULT 1 CHECK (attempt_count >= 1),
  PRIMARY KEY (action, subject_digest, window_start)
);
CREATE INDEX auth_request_limits_window_idx ON auth_request_limits(window_start);

CREATE TABLE user_preferences (
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  preference_key TEXT NOT NULL CHECK (preference_key IN (
    'profile.display_name', 'career.primary_role', 'career.alternate_roles',
    'career.target_cities', 'jobs.salary_min', 'jobs.commute_max_minutes',
    'jobs.accept_remote', 'interview.language', 'interview.feedback_detail',
    'resume.rewrite_style'
  )),
  value_json TEXT CHECK (value_json IS NULL OR
    CASE WHEN json_valid(value_json) THEN json_type(value_json) <> 'null' ELSE 0 END),
  revision INTEGER NOT NULL CHECK (revision >= 1),
  last_event_seq INTEGER NOT NULL CHECK (last_event_seq > 0),
  source TEXT CHECK (source IN ('profile_form', 'conversation')),
  source_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
  updated_at INTEGER NOT NULL CHECK (updated_at >= 0),
  CHECK ((value_json IS NULL AND source IS NULL AND source_message_id IS NULL) OR
         (value_json IS NOT NULL AND source IS NOT NULL)),
  CHECK (source_message_id IS NULL OR source = 'conversation'),
  PRIMARY KEY (user_id, preference_key)
);

CREATE TABLE profile_mutations (
  user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  operation_id TEXT NOT NULL CHECK (length(operation_id) > 0),
  request_digest TEXT NOT NULL CHECK (length(request_digest) = 64),
  preference_key TEXT NOT NULL CHECK (length(preference_key) > 0),
  outcome TEXT NOT NULL CHECK (outcome IN ('applied', 'stale')),
  resulting_revision INTEGER NOT NULL CHECK (resulting_revision >= 0),
  created_at INTEGER NOT NULL CHECK (created_at >= 0),
  PRIMARY KEY (user_id, operation_id)
);
CREATE INDEX profile_mutations_created_idx ON profile_mutations(created_at);

ALTER TABLE sessions ADD COLUMN owner_user_id TEXT REFERENCES users(id);
CREATE INDEX sessions_owner_idx ON sessions(owner_user_id, created);
ALTER TABLE resume_library ADD COLUMN owner_user_id TEXT REFERENCES users(id);
CREATE INDEX resume_library_owner_idx ON resume_library(owner_user_id, deleted);
ALTER TABLE messages ADD COLUMN profile_intent_seq INTEGER CHECK (profile_intent_seq > 0);

PRAGMA user_version=8;
COMMIT;
