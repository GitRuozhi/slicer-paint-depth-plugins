-- PrusaSlicer 3.0+ Lua Plugin API capability probe for Paint Depth.
-- Run inside future PrusaSlicer builds to detect when slicing-pipeline / LayerRegion
-- hooks become available to Lua plugins.

local function probe()
    local caps = {
        has_project = type(project) == "table",
        has_slicing = type(slicing) == "table",
        has_pipeline_hook = type(slicing) == "table" and type(slicing.register_step_hook) == "function",
        has_layer_regions = type(slicing) == "table" and type(slicing.LayerRegion) ~= "nil",
        has_clipper = type(geometry) == "table" and type(geometry.offset_ex) == "function",
    }
    return caps
end

return { probe = probe }
