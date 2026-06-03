def plan_straight_paths(robots, slots, assignments):
    paths = {}
    for robot in robots:
        robot_id = robot.robot_id
        slot_index = assignments[robot_id]
        target_slot = slots[slot_index]
        paths[robot_id] = [target_slot]
    return paths