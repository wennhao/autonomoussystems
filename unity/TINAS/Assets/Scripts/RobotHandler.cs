using System;
using System.Collections.Generic;
using M2MqttUnity.Examples;
using TMPro;
using UnityEngine;

public class RobotHandler : MonoBehaviour
{
    [SerializeField]
    private GameObject robotPrefab;

    public List<Robot> robots = new List<Robot>();

    [SerializeField]
    private TMP_Text robotConnection;

    // Start is called once before the first execution of Update after the MonoBehaviour is created
    void Start()
    {
        const int amountOfRobots = 3;
        for (int i = 0; i < amountOfRobots; i++)
        {
            var rrr = UnityEngine.Random.Range(-40.0f, 40.0f);
            // Spawn robots
            SpawnRobot(i + 3, new Vector3(-40 + i * ((100 - 20) / Mathf.Max(amountOfRobots, 1)), 10, rrr));
        }
    }

    // Update is called once per frame
    void Update()
    {
        string robotConnectionInfo = "";
        foreach (Robot r in robots)
        {
            try
            {
                bool con = r.GetComponent<RobotMQTT>().connected;
                robotConnectionInfo += $"Robot {r.id} connection: {con}\n";
            }
            catch
            {
                Debug.LogError($"Robot {r.id} is missing an MQTT script");
            }
        }

        robotConnection.text = robotConnectionInfo;
    }

    public GameObject SpawnRobot(int id, Vector3 position)
    {
        if (GetRobotByID(id) != null)
        {
            Debug.LogWarning("Robot with ID " + id + " already exists");
            return null;
        }

        GameObject robot = Instantiate(robotPrefab, position, Quaternion.identity);

        try
        {
            Robot robotScript = robot.GetComponent<Robot>();
            robotScript.id = id;
            robots.Add(robotScript);
            return robot;
        } 
        catch (Exception e)
        {
            Debug.LogError("SpawnRobot error: " + e);
            Destroy(robot);
            return null;
        }
    }

    public void RemoveRobot(int id)
    {
        Robot robot = GetRobotByID(id);
        if (robot == null) return;

        robot.Delete();
        robots.Remove(robot);
    }

    public void MessageRobot(int id, String message)
    {
        Robot robot = GetRobotByID(id);
        if (robot == null)
        {
            Debug.LogWarning("No robot found with ID " + id);
            return;
        }

        Debug.Log("Sending message " + message + " to robot with ID " + id);
        robot.Message(message);
    }

    private Robot GetRobotByID(int id)
    {
        foreach (Robot robot in robots)
        {
            if (robot.id == id)
            {
                return robot;
            }
        }

        return null;
    }
}