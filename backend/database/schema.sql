CREATE TABLE IF NOT EXISTS companies (
 id serial PRIMARY KEY, name text NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
 id serial PRIMARY KEY, company_id int NOT NULL REFERENCES companies,
 name text NOT NULL, email text UNIQUE NOT NULL CHECK(email=lower(email)),
 password_hash text NOT NULL,
 role text NOT NULL CHECK(role IN ('Owner','Manager','Team Member')),
 UNIQUE(company_id,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_owner ON users(company_id) WHERE role='Owner';
CREATE TABLE IF NOT EXISTS teams (
 id serial PRIMARY KEY, company_id int NOT NULL REFERENCES companies,
 name text NOT NULL, manager_id int NOT NULL,
 UNIQUE(company_id,id),
 FOREIGN KEY(company_id,manager_id) REFERENCES users(company_id,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS team_name ON teams(company_id,lower(name));
CREATE TABLE IF NOT EXISTS memberships (
 company_id int NOT NULL, team_id int NOT NULL, user_id int NOT NULL,
 PRIMARY KEY(company_id,team_id,user_id),
 FOREIGN KEY(company_id,team_id) REFERENCES teams(company_id,id),
 FOREIGN KEY(company_id,user_id) REFERENCES users(company_id,id)
);
CREATE TABLE IF NOT EXISTS incidents (
 id serial PRIMARY KEY, company_id int NOT NULL, team_id int NOT NULL,
 reporter_id int NOT NULL, assignee_id int,
 title text NOT NULL, description text NOT NULL,
 priority text NOT NULL CHECK(priority IN ('P1','P2','P3','P4')),
 status text NOT NULL DEFAULT 'Open' CHECK(status IN ('Open','In progress','Resolved')),
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 version int NOT NULL DEFAULT 1,
 FOREIGN KEY(company_id,team_id) REFERENCES teams(company_id,id),
 FOREIGN KEY(company_id,reporter_id) REFERENCES users(company_id,id),
 FOREIGN KEY(company_id,team_id,assignee_id) REFERENCES memberships(company_id,team_id,user_id)
);
CREATE INDEX IF NOT EXISTS incident_feed ON incidents(company_id,updated_at DESC);
CREATE TABLE IF NOT EXISTS repositories (
 id serial PRIMARY KEY, company_id int NOT NULL REFERENCES companies,
 name text NOT NULL, url text NOT NULL, UNIQUE(company_id,url)
);
-- A team ID is its permanent room ID. DMs use the two endpoint IDs.
CREATE TABLE IF NOT EXISTS messages (
 id serial PRIMARY KEY, company_id int NOT NULL, sender_id int NOT NULL,
 team_id int, recipient_id int, body text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK(num_nonnulls(team_id,recipient_id)=1 AND sender_id IS DISTINCT FROM recipient_id),
 FOREIGN KEY(company_id,sender_id) REFERENCES users(company_id,id),
 FOREIGN KEY(company_id,team_id) REFERENCES teams(company_id,id),
 FOREIGN KEY(company_id,recipient_id) REFERENCES users(company_id,id)
);
CREATE INDEX IF NOT EXISTS team_history ON messages(company_id,team_id,id DESC);
CREATE INDEX IF NOT EXISTS dm_history ON messages(company_id,sender_id,recipient_id,id DESC);

-- Private AI task history and draft changes, scoped to the workspace user.
CREATE TABLE IF NOT EXISTS assistant_tasks (
 id serial PRIMARY KEY,
 company_id int NOT NULL,
 user_id int NOT NULL,
 repo_id int NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
 title text NOT NULL,
 revision int NOT NULL DEFAULT 1,
 payload jsonb NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY (company_id,user_id) REFERENCES users(company_id,id)
);
CREATE INDEX IF NOT EXISTS assistant_tasks_owner ON assistant_tasks(company_id,user_id,updated_at DESC);

-- Operational metadata only. Prompts and outputs never enter the job log.
CREATE TABLE IF NOT EXISTS ai_jobs (
 id text PRIMARY KEY,
 company_id int NOT NULL,
 user_id int NOT NULL,
 repo_id int NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
 fingerprint text NOT NULL,
 run text NOT NULL,
 status text NOT NULL DEFAULT 'queued',
 stage text NOT NULL DEFAULT 'Queued',
 attempts int NOT NULL DEFAULT 0,
 created_at timestamptz NOT NULL DEFAULT now(),
 started_at timestamptz,
 finished_at timestamptz,
 deadline timestamptz NOT NULL,
 error_code int,
 FOREIGN KEY(company_id,user_id) REFERENCES users(company_id,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ai_one_active ON ai_jobs(fingerprint) WHERE finished_at IS NULL;
CREATE INDEX IF NOT EXISTS ai_deadlines ON ai_jobs(deadline) WHERE finished_at IS NULL;
CREATE INDEX IF NOT EXISTS ai_recent ON ai_jobs(user_id,created_at DESC);

-- The migration runs under the existing application startup advisory lock.
-- PostgreSQL fills existing rows and allocates the next number on insert.
DO $migration$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid='incidents'::regclass
                AND attname='number' AND NOT attisdropped) THEN
  ALTER TABLE incidents ADD COLUMN number integer GENERATED ALWAYS AS IDENTITY
   (MINVALUE 100000 START WITH 100000 MAXVALUE 999999 NO CYCLE)
   CHECK (number BETWEEN 100000 AND 999999) UNIQUE;
 END IF;
END;
$migration$;
CREATE UNIQUE INDEX IF NOT EXISTS incident_company_id ON incidents(company_id,id);
CREATE TABLE IF NOT EXISTS work_notes (
 id serial PRIMARY KEY,
 company_id integer NOT NULL,
 incident_id integer NOT NULL,
 author_id integer NOT NULL,
 body text NOT NULL CHECK (char_length(btrim(body)) BETWEEN 1 AND 4000),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(company_id,incident_id) REFERENCES incidents(company_id,id) ON DELETE CASCADE,
 FOREIGN KEY(company_id,author_id) REFERENCES users(company_id,id)
);
CREATE INDEX IF NOT EXISTS work_notes_history ON work_notes(company_id,incident_id,id DESC);
