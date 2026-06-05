from scipy.optimize import linear_sum_assignment


def assign_hungarian(robots, slots):
    """Assign each robot to one slot, minimizing total Euclidean distance.

    Returns a dict mapping robot_id -> slot index. Uses the Hungarian
    algorithm (globally optimal) via scipy.
    """
    if not robots or not slots:
        return {}

    # Row i of the cost matrix corresponds to robots[i]; column j to slots[j].
    cost_matrix = []
    for robot in robots:
        row = []
        for slot_x, slot_y in slots:
            dx = slot_x - robot.pose.x
            dy = slot_y - robot.pose.y
            row.append((dx * dx + dy * dy) ** 0.5)
        cost_matrix.append(row)

    # row_indices and col_indices are parallel: robot at row_indices[k]
    # is assigned to slot col_indices[k].
    row_indices, col_indices = linear_sum_assignment(cost_matrix)

    assignments = {}
    for row, col in zip(row_indices, col_indices):
        robot_id = robots[row].robot_id
        assignments[robot_id] = int(col)
    return assignments
