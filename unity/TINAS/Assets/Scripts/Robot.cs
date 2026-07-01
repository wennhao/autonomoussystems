using System;
using System.Collections.Generic;
using M2MqttUnity.Examples;
using UnityEngine;

public class Robot : MonoBehaviour
{
    public int id;
    private double lastCommandTimestamp = -1;
    private RobotMessage lastMessage = new RobotMessage();

    private float turn = 0;
    private float distance = 0;
    private bool halt = true;

    private const float TURN_90_MS = 1000; // per second
    private const float turnThreshold = 0.01f;

    private const float DIST_PER_SEC = 5f; // per second
    private const float distanceThreshold = 0.1f;

    // Start is called once before the first execution of Update after the MonoBehaviour is created
    void Start()
    {
        
    }

    // Update is called once per frame
    void Update()
    {
        if (lastMessage != null && !halt)
        {
            if (Mathf.Abs(turn) > turnThreshold)
            {
                Turn();
            } else if (distance > distanceThreshold)
            {
                Move();
            }
        }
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

            if (decodedMessage.sequence <= lastMessage.sequence)
            {
                Debug.LogWarning("Outdated sequence number for message " + message);
                return;
            }

            lastMessage = decodedMessage;

            Command(decodedMessage.command);
        }
        catch (Exception e)
        {
            Debug.LogError("Error decoding message " + message + ": " + e);
        }
    }

    private void Command(string command)
    {
        switch (command) {
            case "move":
                Debug.Log($"[{id}] Turning {lastMessage.turn} radians and moving {lastMessage.distance} distance");
                halt = false;
                // if (lastMessage.turn == null || lastMessage.distance == null)
                // {
                //     Debug.LogError("Move command does not have proper turn and/or distance values");
                //     return;
                // }
                turn = RobotHandlerMQTT.ServerTurnToUnityYaw(lastMessage.turn, transform.eulerAngles.y);
                distance = RobotHandlerMQTT.MetersToUnityDistance(
                    lastMessage.distance,
                    (transform.eulerAngles.y * Mathf.Deg2Rad + turn) * Mathf.Rad2Deg
                );
                break;
            case "halt":
                Debug.Log($"[{id}] Halting.");
                halt = true;
                turn = 0;
                distance = 0;
                break;
            default:
                Debug.LogWarning("Command " + command + " not recognised");
                break;
        }
    }

    private void Turn()
    {
        float turnPerSecond = (Mathf.PI / 2) / (TURN_90_MS / 1000);
        float maxStep = turnPerSecond * Time.deltaTime;
        float step = Mathf.Clamp(turn, -maxStep, maxStep);

        transform.Rotate(0f, step * Mathf.Rad2Deg, 0f);
        turn -= step;

        if (Mathf.Abs(turn) <= turnThreshold) turn = 0;
    }

    private void Move()
    {
        
        float maxStep = DIST_PER_SEC * Time.deltaTime;
        float step = Mathf.Clamp(distance, -maxStep, maxStep);

        transform.Translate(0f, 0f, step);
        distance -= step;

        if (distance <= distanceThreshold) distance = 0;
    }
}

[System.Serializable]
public class RobotMessage
{
    public double timestamp = -1;
    public int robot_id = -1;
    public string command = "halt";
    public float turn = 0;
    public float distance = 0;
    public int sequence = -1;
}
