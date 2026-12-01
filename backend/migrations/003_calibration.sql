-- 湿摩擦仪器校差、裁片签收与复检台账。
-- 所有写操作在事务内先按目标行加锁，事件以自增 seq 记录入账先后，应用层以“先入账为准”裁决并发。
CREATE TABLE instruments (
    id uuid PRIMARY KEY,
    code text NOT NULL UNIQUE CHECK (char_length(code) BETWEEN 2 AND 40),
    is_baseline boolean NOT NULL DEFAULT false,
    created_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
-- 全厂同一时刻只能有一台基准仪，校差链都以它为根。
CREATE UNIQUE INDEX instruments_single_baseline ON instruments (is_baseline) WHERE is_baseline;

-- 入账先后序号，签收与作废并发时以先取得该序列者为准。
CREATE SEQUENCE comparison_ledger_seq;

CREATE TABLE comparisons (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    seq bigint NOT NULL UNIQUE DEFAULT nextval('comparison_ledger_seq'),
    instrument_a uuid NOT NULL REFERENCES instruments(id),
    instrument_b uuid NOT NULL REFERENCES instruments(id),
    reading_a numeric(8,4) NOT NULL CHECK (reading_a BETWEEN 0.02 AND 1.6),
    reading_b numeric(8,4) NOT NULL CHECK (reading_b BETWEEN 0.02 AND 1.6),
    tolerance numeric(8,4) NOT NULL CHECK (tolerance >= 0),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','voided')),
    voided_at timestamptz,
    voided_by uuid REFERENCES users(id),
    void_reason text CHECK (void_reason IS NULL OR char_length(void_reason) BETWEEN 8 AND 600),
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (instrument_a <> instrument_b)
);
-- 同一对仪器可多次留痕（作废后重测），故只对有效比对加唯一约束。
CREATE UNIQUE INDEX comparisons_active_pair ON comparisons (
    least(instrument_a, instrument_b), greatest(instrument_a, instrument_b)
) WHERE status = 'active';
CREATE INDEX comparisons_status ON comparisons (status, seq);

CREATE TABLE acceptance_receipts (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id),
    coupon_id text NOT NULL CHECK (char_length(coupon_id) BETWEEN 1 AND 48),
    instrument_id uuid NOT NULL REFERENCES instruments(id),
    wet_reading numeric(8,4) NOT NULL CHECK (wet_reading BETWEEN 0.02 AND 1.6),
    original_grade integer NOT NULL CHECK (original_grade BETWEEN 1 AND 9),
    status text NOT NULL CHECK (status IN ('accepted','blocked')),
    reason text NOT NULL CHECK (char_length(reason) BETWEEN 4 AND 300),
    basis jsonb NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, coupon_id)
);
CREATE INDEX receipts_run ON acceptance_receipts (run_id, created_at DESC);
CREATE INDEX receipts_status ON acceptance_receipts (status);

CREATE TABLE recheck_orders (
    id uuid PRIMARY KEY,
    receipt_id uuid NOT NULL REFERENCES acceptance_receipts(id),
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved')),
    reason text NOT NULL CHECK (char_length(reason) BETWEEN 8 AND 600),
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    resolved_by uuid REFERENCES users(id),
    resolution_note text CHECK (resolution_note IS NULL OR char_length(resolution_note) BETWEEN 8 AND 600)
);
-- 每张签收单至多保留一张未结复检单，重试不重复派单。
CREATE UNIQUE INDEX recheck_open_per_receipt ON recheck_orders (receipt_id) WHERE status = 'open';
CREATE INDEX recheck_status ON recheck_orders (status, created_at DESC);
