-- Everything the pipeline must not forget. Safe to run again and again.

create table if not exists stations (
    number      int generated always as identity primary key,
    station_id  text unique not null,       -- the operator's id
    name        text not null,
    latitude    float8 not null,
    longitude   float8 not null,
    capacity    int not null,
    updated_at  timestamptz not null default now()
);

-- One row is one model's answer for the whole city at one moment. The lists line up: the third
-- number in `risk` belongs to the third station in `stations`.
create table if not exists predictions (
    slot        timestamptz not null,       -- the 12 minutes this prediction stands for
    model       text not null,
    wait        smallint not null,          -- minutes ahead
    made_at     timestamptz not null,       -- the time of the reading it was made from
    version     text not null,
    stations    int[] not null,
    bikes       smallint[] not null,        -- bikes at that moment
    risk        real[] not null,            -- the chance of no bike after `wait` minutes
    later       smallint[],                 -- what happened: bikes then, blank when closed
    checked_at  timestamptz,                -- set without `later` when there was no reading
    primary key (slot, model, wait)
);
create index if not exists unchecked on predictions (made_at) where checked_at is null;

-- The scores of one day. They stay when the predictions themselves are cleaned up.
create table if not exists daily_scores (
    day         date not null,              -- in New York
    model       text not null,
    wait        smallint not null,
    moments     int not null,               -- predictions checked
    warnings    int not null,               -- the riskiest 1% of moments with a bike
    came_true   int not null,
    ran_out     int not null,               -- had a bike, and then had none
    squared_error float8 not null,          -- added up, so days can be combined
    buckets     jsonb not null,             -- ten groups of [count, sum of risk, empty]
    primary key (day, model, wait)
);
