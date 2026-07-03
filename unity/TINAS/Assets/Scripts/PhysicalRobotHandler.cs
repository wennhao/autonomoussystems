using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using uPLibrary.Networking.M2Mqtt;
using uPLibrary.Networking.M2Mqtt.Messages;
using M2MqttUnity;
using TMPro;
using Unity.VisualScripting;
using UnityEditor.Networking.PlayerConnection;
using UnityEditor.EditorTools;

/// <summary>
/// Examples for the M2MQTT library (https://github.com/eclipse/paho.mqtt.m2mqtt),
/// </summary>
namespace M2MqttUnity.Examples
{
    /// <summary>
    /// Script for testing M2MQTT with a Unity UI
    /// </summary>
    public class PhysicalRobotHandler : M2MqttUnityClient
    {

        [Header("--------------------")]
        [SerializeField]
        private RobotHandlerMQTT robotHandlerMQTT;

        [SerializeField]
        private GameObject physicalRobotPrefab;

        private List<PhysicalRobot> physicalRobots = new List<PhysicalRobot>();

        public bool connected = false;

        private string brokerAddressOverride = MainInfo.brokerAddress;
        private int brokerPortOverride = MainInfo.brokerPort;

        private const string camTopic = "swarm/camera/frames";

        int lastFrame = -1;

        const float groundY = 6.5f;

        public void TestPublish()
        {
            client.Publish("M2MQTT_Unity/test", System.Text.Encoding.UTF8.GetBytes("Test message"), MqttMsgBase.QOS_LEVEL_EXACTLY_ONCE, false);
        }

        protected override void OnConnecting()
        {
            base.OnConnecting();
        }

        protected override void OnConnected()
        {
            base.OnConnected();
            connected = true;
        }

        protected override void SubscribeTopics()
        {
            client.Subscribe(new string[] { camTopic }, new byte[] { MqttMsgBase.QOS_LEVEL_EXACTLY_ONCE });
        }

        protected override void UnsubscribeTopics()
        {
            client.Unsubscribe(new string[] { camTopic });
        }

        protected override void OnConnectionFailed(string errorMessage)
        {
            //RobotLog(Logtype.Warning, "CONNECTION FAILED! " + errorMessage);
            connected = false;
        }

        protected override void OnDisconnected()
        {
            //RobotLog(Logtype.Info, "Disconnected.");
            connected = false;
        }

        protected override void OnConnectionLost()
        {
            //RobotLog(Logtype.Warning, "CONNECTION LOST!");
            connected = false;
        }


        protected override void Start()
        {
            this.brokerAddress = brokerAddressOverride;
            this.brokerPort = brokerPortOverride;
            autoConnect = true;

            base.Start();

            physicalRobots.Clear();
        }

        protected override void DecodeMessage(string topic, byte[] message)
        {
            string msg = System.Text.Encoding.UTF8.GetString(message);
            Debug.Log("Received: " + msg);
            if (CompareTopic(topic, camTopic))
            {
                try
                {
                    // Decode json
                    PhysicalCameraMessage decodedMessage = JsonUtility.FromJson<PhysicalCameraMessage>(msg);

                    if (decodedMessage.robots.Length < 1)
                    {
                        Debug.Log("No physical robots present/detected");
                        return;
                    }

                    if (decodedMessage.frame_id <= lastFrame)
                    {
                        Debug.LogWarning("Outdated sequence number for message " + message);
                        return;
                    }

                    lastFrame = decodedMessage.frame_id;

                    foreach (RobotInfo robotInfo in decodedMessage.robots)
                    {
                        PhysicalRobot robot = GetPhysicalRobotByID(robotInfo.robot_id);
                        if (robot == null)
                        {
                            if (robotInfo.robot_id < 10)
                            SpawnPhysicalRobot(robotInfo.robot_id, robotInfo.x, robotInfo.y, robotInfo.theta);
                        } else
                        {
                            SetPhysicalRobot(robot.gameObject, robotInfo.x, robotInfo.y, robotInfo.theta);
                        }
                    }
                } 
                catch (Exception e)
                {
                    Debug.Log("Error decoding message " + msg + " on topic " + topic + ": " + e);
                }
            }
        }

        private PhysicalRobot GetPhysicalRobotByID(int id)
        {
            foreach (PhysicalRobot robot in physicalRobots)
            {
                if (robot.id == id)
                {
                    return robot;
                }
            }

            return null;
        }

        private void SpawnPhysicalRobot(int id, float x, float y, float theta)
        {
            GameObject gameObject = Instantiate(physicalRobotPrefab);
            SetPhysicalRobot(gameObject, x, y, theta);
            physicalRobots.Add(new PhysicalRobot{id = id, gameObject = gameObject});
        }

        private void SetPhysicalRobot(GameObject robot, float x, float y, float theta)
        {
            Vector3 unityPos = robotHandlerMQTT.ServerPositionToUnity(new Vector2(x, y));
            robot.transform.position = new Vector3(unityPos.x, groundY, unityPos.z); // xy -> xz
            float unityRot = RobotHandlerMQTT.ServerHeadingToUnityYaw(theta) * Mathf.Rad2Deg;
            robot.transform.rotation = Quaternion.Euler(0, unityRot, 0);
        }

        protected override void Update()
        {
            base.Update(); // call ProcessMqttEvents()
        }

        private void OnDestroy()
        {
            Disconnect();
        }

        public bool CompareTopic(string topic, string filter)
        {
            var topicLevels = topic.Split('/');
            var filterLevels = filter.Split('/');

            for (int i = 0; i < filterLevels.Length; i++)
            {
                if (i >= topicLevels.Length) return false;

                if (filterLevels[i] == "#") return true;

                if (filterLevels[i] == "+") continue;

                if (filterLevels[i] != topicLevels[i]) return false;
            }

            return topicLevels.Length == filterLevels.Length;
        }
    }
}

[System.Serializable]
public class PhysicalCameraMessage
{
    public int frame_id = -1;
    public RobotInfo[] robots;
}

[System.Serializable]
public class RobotInfo
{
    public int robot_id;
    public float x;
    public float y;
    public float theta;
    public float confidence;
}

[System.Serializable]
public class PhysicalRobot
{
    public int id {get; set;}
    public GameObject gameObject {get; set;}
}