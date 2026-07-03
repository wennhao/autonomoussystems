using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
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
        public bool connected = false;

        private const string cameraTopic = "swarm/simulated/frames";

        private int messageID = 0;
        [SerializeField]
        private float mqttMsgDelaySeconds = 0.2f;
        private float lastMsgSentTime = 0;

        private string brokerAddressOverride = MainInfo.brokerAddress;
        private int brokerPortOverride = MainInfo.brokerPort;

        [Header("Arena calibration")]
        [SerializeField]
        private float arenaWidthMeters = 1.0f;
        [SerializeField]
        private float arenaHeightMeters = 0.8f;
        [SerializeField]
        private Vector2 unityArenaMin = new Vector2(-40f, -40f);
        [SerializeField]
        private Vector2 unityArenaMax = new Vector2(40f, 40f);

        private static float metersPerUnityX = 1f / 80f;
        private static float metersPerUnityZ = 0.8f / 80f;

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
            UpdateArenaScale();
            this.brokerAddress = brokerAddressOverride;
            this.brokerPort = brokerPortOverride;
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
            UpdateArenaScale();

            foreach (Robot robot in robotHandler.robots)
            {
                Vector3 position = robot.gameObject.transform.position;
                Vector2 arenaPosition = UnityToArenaMeters(position);
                float heading = UnityYawToServerHeading(robot.gameObject.transform.eulerAngles.y);

                // y is the robot's z position, since we need only the horizontal (XZ) plane's positions
                robotInfo += $"{{\"robot_id\":{robot.id},\"x\":{F(arenaPosition.x)},\"y\":{F(arenaPosition.y)},\"theta\":{F(heading)},\"confidence\":0.95}},";
            }
            
            if (robotInfo.Length > 0) robotInfo = robotInfo.Remove(robotInfo.Length - 1); // Remove final comma

            string message = $"{{\"timestamp\":{F(lastMsgSentTime)},\"message_id\":{messageID},\"source\":\"unity\",\"coordinate_frame\":\"arena_metres\",\"theta_units\":\"radians\",\"robots\":[{robotInfo}]}}";

            messageID++;

            SendCameraMessage(message);
        }

        private void UpdateArenaScale()
        {
            float unityWidth = Mathf.Max(0.0001f, unityArenaMax.x - unityArenaMin.x);
            float unityDepth = Mathf.Max(0.0001f, unityArenaMax.y - unityArenaMin.y);
            metersPerUnityX = Mathf.Max(0.0001f, arenaWidthMeters) / unityWidth;
            metersPerUnityZ = Mathf.Max(0.0001f, arenaHeightMeters) / unityDepth;
        }

        private Vector2 UnityToArenaMeters(Vector3 position)
        {
            return new Vector2(
                (position.x - unityArenaMin.x) * metersPerUnityX,
                (position.z - unityArenaMin.y) * metersPerUnityZ
            );
        }

        public static float UnityYawToServerHeading(float unityYawDegrees)
        {
            float yaw = unityYawDegrees * Mathf.Deg2Rad;
            float forwardX = Mathf.Sin(yaw) * metersPerUnityX;
            float forwardY = Mathf.Cos(yaw) * metersPerUnityZ;
            return Mathf.Atan2(forwardY, forwardX);
        }

        public static float ServerTurnToUnityYaw(float serverTurnRadians)
        {
            return -serverTurnRadians;
        }

        public static float ServerTurnToUnityYaw(float serverTurnRadians, float currentUnityYawDegrees)
        {
            float currentHeading = UnityYawToServerHeading(currentUnityYawDegrees);
            float targetHeading = WrapRadians(currentHeading + serverTurnRadians);
            float targetUnityYaw = ServerHeadingToUnityYaw(targetHeading);
            float currentUnityYaw = currentUnityYawDegrees * Mathf.Deg2Rad;
            return WrapRadians(targetUnityYaw - currentUnityYaw);
        }

        public static float MetersToUnityDistance(float distanceMeters)
        {
            float averageMetersPerUnityUnit = Mathf.Max(0.0001f, (metersPerUnityX + metersPerUnityZ) * 0.5f);
            return distanceMeters / averageMetersPerUnityUnit;
        }

        public static float MetersToUnityDistance(float distanceMeters, float unityYawDegrees)
        {
            float yaw = unityYawDegrees * Mathf.Deg2Rad;
            float metersPerUnityAlongForward = Mathf.Sqrt(
                Mathf.Pow(Mathf.Sin(yaw) * metersPerUnityX, 2f) +
                Mathf.Pow(Mathf.Cos(yaw) * metersPerUnityZ, 2f)
            );
            return distanceMeters / Mathf.Max(0.0001f, metersPerUnityAlongForward);
        }

        public Vector3 ServerPositionToUnity(Vector2 position)
        {
            return new Vector3(
                position.x / metersPerUnityX + unityArenaMin.x,
                0,
                position.y / metersPerUnityZ + unityArenaMin.y
            );
        }

        public static float ServerHeadingToUnityYaw(float serverHeadingRadians)
        {
            float unityForwardX = Mathf.Cos(serverHeadingRadians) / metersPerUnityX;
            float unityForwardZ = Mathf.Sin(serverHeadingRadians) / metersPerUnityZ;
            return Mathf.Atan2(unityForwardX, unityForwardZ);
        }

        private static float WrapRadians(float radians)
        {
            return Mathf.Atan2(Mathf.Sin(radians), Mathf.Cos(radians));
        }

        private static string F(float value)
        {
            return value.ToString("0.####", CultureInfo.InvariantCulture);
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
