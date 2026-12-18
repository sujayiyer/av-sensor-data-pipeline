-- Annotation counts and LiDAR evidence by distance from the ego vehicle.
-- Far boxes have fewer points; a model's recall usually drops in the same bands.
with bands as (
    {% for band in var('distance_bands') %}
    select
        '{{ band[0] }}-{{ band[1] }} m' as distance_band,
        {{ band[0] }} as lower_m,
        {{ band[1] }} as upper_m,
        {{ loop.index }} as band_order
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
),

boxes as (
    select a.*, f.split
    from {{ source('silver', 'annotations') }} a
    join {{ ref('frame_context') }} f on f.frame_id = a.frame_id
)

select
    b.split,
    b.category,
    coalesce(bands.distance_band, 'outside bands') as distance_band,
    coalesce(bands.band_order, 99) as band_order,
    count(*) as n_boxes,
    round(avg(b.num_lidar_pts), 1) as avg_lidar_pts,
    median(b.num_lidar_pts) as median_lidar_pts
from boxes b
left join bands on b.distance_to_ego_m >= bands.lower_m and b.distance_to_ego_m < bands.upper_m
group by all
order by b.split, b.category, band_order
