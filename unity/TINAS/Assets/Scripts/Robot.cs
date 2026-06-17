using System;
using System.Collections.Generic;
using UnityEngine;

public class Robot : MonoBehaviour
{
    public int id;
    private int sequence = 0;
    private string command;
    private Waypoint waypoint;
    private double lastCommandTimestamp = -1;
    private RobotMessage lastMessage;

    // Start is called once before the first execution of Update after the MonoBehaviour is created
    void Start()
    {
        
    }

    // Update is called once per frame
    void Update()
    {
        
    }

    public void Delete()
    {
        Debug.Log("Deleting robot with ID " + id);
        Destroy(gameObject);
    }

    public void Message(string message)
    {
        try
        {
            // Decode json
            RobotMessage decodedMessage = JsonUtility.FromJson<RobotMessage>(message);

            if (decodedMessage.robot_id != id)
            {
                Debug.LogWarning("Robot with ID " + id + " received message with different robot_id: " + message);
                return;
            }

            lastCommandTimestamp = decodedMessage.timestamp;

            if (decodedMessage.sequence <= sequence)
            {
                Debug.LogWarning("Outdated sequence number for message " + message);
                return;
            }

            command = decodedMessage.command;
            waypoint = decodedMessage.waypoint;
            Command(command);

            lastMessage = decodedMessage;
        }
        catch (Exception e)
        {
            Debug.LogError("Error decoding message " + message + ": " + e);
        }
    }

    private void Command(string command)
    {
        switch (command) {
            case "goto":
                if (waypoint == null)
                {
                    Debug.LogWarning("Waypoint is null");
                    return;
                }

                Debug.Log("Going to (" + waypoint.x + ", " + waypoint.y + ")");
                break;
            default:
                Debug.LogWarning("Command " + command + " not recognised");
                break;
        }
    }
}

[System.Serializable]
public class RobotMessage
{
    public double timestamp = -1;
    public int robot_id = -1;
    public string command;
    public Waypoint waypoint;
    public int sequence;
}

[System.Serializable]
public class Waypoint
{
    public float x;
    public float y;
}