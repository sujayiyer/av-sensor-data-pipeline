{{ config(severity="warn") }}
-- Expected frames per scene come from the dataset itself (scene.nbr_samples), never a hard-coded
-- number. Fails when silver lost frames (e.g. quarantined) or gained unexpected ones.
select s.name, s.n_frames as expected, count(f.frame_id) as actual
from {{ source('silver', 'scenes') }} s
left join {{ source('silver', 'frames') }} f on f.scene_id = s.scene_id
group by s.name, s.n_frames
having count(f.frame_id) != s.n_frames
