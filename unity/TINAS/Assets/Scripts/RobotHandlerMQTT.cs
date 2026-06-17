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

namespace M2MqttUnity.Examples
{
    public class RobotHandlerMQTT : M2MqttUnityClient
    {
        private const string setBrokerAddress = MainInfo.brokerAddress;
        private const int setBrokerPort = MainInfo.brokerPort;

        public bool connected = false;

        private const string cameraTopic = "swarm/simulated/frames";

        private int messageID = 0;
        private const int mqttMsgDelaySeconds = 5;
        private float lastMsgSentTime = 0;

        [SerializeField]
        private RobotHandler robotHandler;

        [SerializeField]
        private TMP_Text camConnection;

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
            client.Subscribe(new string[] { cameraTopic }, new byte[] { MqttMsgBase.QOS_LEVEL_EXACTLY_ONCE });
        }

        protected override void UnsubscribeTopics()
        {
            client.Unsubscribe(new string[] { cameraTopic });
        }

        protected override void OnConnectionFailed(string errorMessage)
        {
            CameraLog(Logtype.Warning, "CONNECTION FAILED! " + errorMessage);
            connected = false;
        }

        protected override void OnDisconnected()
        {
            CameraLog(Logtype.Info, "Disconnected.");
            connected = false;
        }

        protected override void OnConnectionLost()
        {
            CameraLog(Logtype.Warning, "CONNECTION LOST!");
            connected = false;
        }


        protected override void Start()
        {
            this.brokerAddress = setBrokerAddress;
            this.brokerPort = setBrokerPort;
            autoConnect = true;

            CameraLog(Logtype.Info, "Ready.");
            base.Start();
        }

        protected override void DecodeMessage(string topic, byte[] message)
        {
            CameraLog(Logtype.Info, $"Camera received message {message} on topic {topic}, but the camera does not handle messages");
        }

        //int seq = 0;
        protected override void Update()
        {
            base.Update(); // call ProcessMqttEvents()

            float timeNow = Time.realtimeSinceStartup;

            if (connected)
            {
                if (timeNow - lastMsgSentTime > mqttMsgDelaySeconds)
                {
                    lastMsgSentTime = timeNow;
                    SendRobotInfo();

                    // TEST ==========
                    // Robot r = robotHandler.robots[UnityEngine.Random.Range(0, robotHandler.robots.Count)];
                    // seq++;
                    // string newMsg = $"{{\"timestamp\":{timeNow},\"robot_id\":{r.id},\"command\":\"move\",\"turn\":{(UnityEngine.Random.Range(0, 4) - 1) * 1.57079632679},\"distance\":{UnityEngine.Random.Range(5f, 30f)},\"sequence\":{seq}}}";
                    // client.Publish($"swarm/robots/{r.id}/commands", System.Text.Encoding.UTF8.GetBytes(newMsg), MqttMsgBase.QOS_LEVEL_EXACTLY_ONCE, false);
                    // ===============
                }
            }

            camConnection.text = "Camera connected: " + connected;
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
        
        private void SendRobotInfo()
        {
            string robotInfo = "";

            foreach (Robot robot in robotHandler.robots)
            {
                Vector3 position = robot.gameObject.transform.position;
                float rotation = robot.gameObject.transform.eulerAngles.y;

                // y is the robot's z position, since we need only the horizontal (XZ) plane's positions
                robotInfo += $"{{\"robot_id\":{robot.id},\"x\":{position.x},\"y\":{position.z},\"theta\":{rotation}}},";
            }
            
            if (robotInfo.Length > 0) robotInfo = robotInfo.Remove(robotInfo.Length - 1); // Remove final comma

            string message = $"{{\"timestamp\":{lastMsgSentTime},\"message_id\":{messageID},\"robots\":[{robotInfo}]}}";

            messageID++;

            SendCameraMessage(message);
        }

        private void SendCameraMessage(string message)
        {
            client.Publish(cameraTopic, System.Text.Encoding.UTF8.GetBytes(message), MqttMsgBase.QOS_LEVEL_EXACTLY_ONCE, false);
            CameraLog(Logtype.Info, $"Camera message published: {message}");
        }

        private void CameraLog(Logtype logtype, string message)
        {
            if (UIControl.cameraLog)
            {
                string outMessage = $"CameraLog: {message}";

                switch (logtype)
                {
                    case Logtype.Info:
                        Debug.Log(outMessage);
                        break;
                    case Logtype.Warning:
                        Debug.LogWarning(outMessage);
                        break;
                    case Logtype.Error:
                        Debug.LogError(outMessage);
                        break;
                    default:
                        Debug.Log(outMessage);
                        break;
                }
            }
        }
    }
}