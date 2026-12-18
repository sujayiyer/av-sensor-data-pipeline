-- LiDAR points per frame, with an outlier flag (Tukey's fences: outside Q1 - 1.5 IQR, Q3 + 1.5 IQR).
-- Very sparse sweeps usually mean a sensor dropout; very dense ones, a merged/duplicated sweep.
with frames as (
    select
        f.frame_id,
        f.scene_name,
        f.split,
        f.timestamp_us,
        p.n_points,
        p.bytes
    from {{ ref('frame_context') }} f
    join {{ source('silver', 'point_cloud_files') }} p on p.lidar_file_key = f.lidar_file_key
),

fences as (
    select
        quantile_cont(n_points, 0.25) as q1,
        quantile_cont(n_points, 0.75) as q3
    from frames
)

select
    frames.*,
    frames.n_points < fences.q1 - 1.5 * (fences.q3 - fences.q1)
        or frames.n_points > fences.q3 + 1.5 * (fences.q3 - fences.q1) as is_outlier
from frames
cross join fences
order by scene_name, timestamp_us
