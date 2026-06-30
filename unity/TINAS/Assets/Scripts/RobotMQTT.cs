/*
The MIT License (MIT)

Copyright (c) 2018 Giovanni Paolo Vigano'

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/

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

enum Logtype {
            Warning,
            Info,
            Error
}

/// <summary>
/// Examples for the M2MQTT library (https://github.com/eclipse/paho.mqtt.m2mqtt),
/// </summary>
namespace M2MqttUnity.Examples
{
    /// <summary>
    /// Script for testing M2MQTT with a Unity UI
    /// </summary>
    public class RobotMQTT : M2MqttUnityClient
    {
        public bool connected = false;

        [Header("MQTT broker")]
        [SerializeField]
        private string brokerAddressOverride = MainInfo.brokerAddress;
        [SerializeField]
        private int brokerPortOverride = MainInfo.brokerPort;

        private const string baseTopic = "swarm/robots/+/commands";
        private string robotTopic;

        private Robot robot;

        public void TestPublish()
        {
            client.Publish("M2MQTT_Unity/test", System.Text.Encoding.UTF8.GetBytes("Test message"), MqttMsgBase.QOS_LEVEL_EXACTLY_ONCE, false);
            RobotLog(Logtype.Info, "Test message published");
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
            client.Subscribe(new string[] { robotTopic }, new byte[] { MqttMsgBase.QOS_LEVEL_EXACTLY_ONCE });
        }

        protected override void UnsubscribeTopics()
        {
            client.Unsubscribe(new string[] { robotTopic });
        }

        protected override void OnConnectionFailed(string errorMessage)
        {
            RobotLog(Logtype.Warning, "CONNECTION FAILED! " + errorMessage);
            connected = false;
        }

        protected override void OnDisconnected()
        {
            RobotLog(Logtype.Info, "Disconnected.");
            connected = false;
        }

        protected override void OnConnectionLost()
        {
            RobotLog(Logtype.Warning, "CONNECTION LOST!");
            connected = false;
        }


        protected override void Start()
        {
            try
            {
                robot = GetComponent<Robot>();
            }
            catch (Exception e)
            {
                RobotLog(Logtype.Error, $"{e}");
            }

            if (robot == null)
            {
                Destroy(gameObject);
                return;
            }

            this.brokerAddress = brokerAddressOverride;
            this.brokerPort = brokerPortOverride;
            autoConnect = true;

            robotTopic = baseTopic.Replace("+", robot.id.ToString());

            RobotLog(Logtype.Info, "Ready.");
            base.Start();
        }

        protected override void DecodeMessage(string topic, byte[] message)
        {
            string msg = System.Text.Encoding.UTF8.GetString(message);
            RobotLog(Logtype.Info, "Received: " + msg);
            if (CompareTopic(topic, robotTopic))
            {
                try
                {
                    string[] topicArray = topic.Split('/');
                    // topicArray = swarm/robots/id/commands
                    ReceiveRobotMessage(int.Parse(topicArray[2]), msg);
                } 
                catch (Exception e)
                {
                    RobotLog(Logtype.Error, "Error decoding message " + msg + " on topic " + topic + ": " + e);
                }
            }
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

        // ============= ROBOT SPECIFIC =============

        private void ReceiveRobotMessage(int id, string message)
        {
            RobotLog(Logtype.Info, "Received message " + message + " for ID " + id);
            robot.Message(message);
        }

        private void RobotLog(Logtype logtype, string message)
        {
            string outMessage = $"RobotLog [{robot.id}]: {message}";

            switch (logtype) {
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
