-- 검수한 가상 사례만 담습니다. 사용자가 쓴 글은 넣지 않습니다.
-- 구조를 바꾸면 표를 지우고 다시 색인합니다. 사례 파일에서 언제든 다시 만들 수 있습니다.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rag_versions (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    provider   text NOT NULL,
    model      text NOT NULL,
    dimensions integer NOT NULL CHECK (dimensions BETWEEN 1 AND 16000),
    active     boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, dimensions)
);

-- 사용 중인 버전은 하나만 있을 수 있습니다.
CREATE UNIQUE INDEX IF NOT EXISTS rag_versions_one_active
    ON rag_versions (active) WHERE active;

CREATE TABLE IF NOT EXISTS rag_cases (
    version_id bigint NOT NULL,
    case_id    text NOT NULL,
    role       text NOT NULL,
    stage      text NOT NULL,
    competency text NOT NULL,
    content    text NOT NULL CHECK (content <> ''),
    dimensions integer NOT NULL,
    embedding  vector NOT NULL,
    PRIMARY KEY (version_id, case_id),
    UNIQUE (version_id, role, stage, competency, content),
    -- 사례의 차원은 버전에 적힌 차원과 같아야 합니다.
    FOREIGN KEY (version_id, dimensions)
        REFERENCES rag_versions (id, dimensions) ON DELETE CASCADE,
    CHECK (vector_dims(embedding) = dimensions),
    -- 영벡터는 거리를 계산할 수 없습니다.
    CHECK (vector_norm(embedding) > 0)
);
