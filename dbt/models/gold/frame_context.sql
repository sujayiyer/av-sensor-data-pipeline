-- Internal helper: every silver frame with its scene and its split.
-- split is 'conflict' when the scene is listed in several splits, 'unassigned' when in none.
{{ config(materialized='ephemeral') }}

with split_counts as (
    select scene_name, count(distinct split) as n_splits
    from {{ source('silver', 'scene_splits') }}
    group by scene_name
)

select
    f.frame_id,
    f.scene_id,
    s.name as scene_name,
    s.location,
    case
        when coalesce(c.n_splits, 0) = 0 then 'unassigned'
        when c.n_splits > 1 then 'conflict'
        else s.split
    end as split,
    f.timestamp_us,
    f.lidar_file_key,
    f.ego_x,
    f.ego_y,
    f.ego_yaw
from {{ source('silver', 'frames') }} f
join {{ source('silver', 'scenes') }} s on s.scene_id = f.scene_id
left join split_counts c on c.scene_name = s.name
