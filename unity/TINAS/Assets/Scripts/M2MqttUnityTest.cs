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

/// <summary>
/// Examples for the M2MQTT library (https://github.com/eclipse/paho.mqtt.m2mqtt),
/// </summary>
namespace M2MqttUnity.Examples
{
    /// <summary>
    /// Script for testing M2MQTT with a Unity UI
    /// </summary>
    public class M2MqttUnityTest : M2MqttUnityClient
    {
        [SerializeField]
        private RobotHandler robotHandler;

        [SerializeField]
        private String setBrokerAddress = "broker.emqx.io";
        [SerializeField]
        private TMP_Text brokerAddressText;
        [SerializeField]
        private int setBrokerPort = 1883;
        [SerializeField]
        private TMP_Text brokerPortText;
        [SerializeField]
        private TMP_Text console;
        [SerializeField]
        private ScrollRect scrollView;

        private bool controlPanelOpened = false;
        [SerializeField]
        private GameObject controlPanel;
        [SerializeField]
        private GameObject openControlPanelButton;
        [SerializeField]
        private GameObject closeControlPanelButton;


        public Button connectButton;
        public Button disconnectButton;
        public Button testPublishButton;
        public Button clearButton;

        private List<string> eventMessages = new List<string>();

        const String robotTopic = "swarm/robots/+/commands";

        public void TestPublish()
        {
            client.Publish("M2MQTT_Unity/test", System.Text.Encoding.UTF8.GetBytes("Test message"), MqttMsgBase.QOS_LEVEL_EXACTLY_ONCE, false);
            Debug.Log("Test message published");
            AddUiMessage("Test message published.");
        }

        public void SetUiMessage(string msg)
        {
            console.text = msg;
        }

        public void AddUiMessage(string msg)
        {
            console.text += msg + "\n";
            Canvas.ForceUpdateCanvases();
            scrollView.verticalNormalizedPosition = 0f;
        }

        protected override void OnConnecting()
        {
            base.OnConnecting();
            SetUiMessage("Connecting to broker on " + brokerAddress + ":" + brokerPort.ToString() + "...\n");
        }

        protected override void OnConnected()
        {
            base.OnConnected();
            SetUiMessage("Connected to broker on " + brokerAddress + "\n");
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
            AddUiMessage("CONNECTION FAILED! " + errorMessage);
        }

        protected override void OnDisconnected()
        {
            AddUiMessage("Disconnected.");
        }

        protected override void OnConnectionLost()
        {
            AddUiMessage("CONNECTION LOST!");
        }


        protected override void Start()
        {
            this.brokerAddress = setBrokerAddress;
            brokerAddressText.text = brokerAddress;
            this.brokerPort = setBrokerPort;
            brokerPortText.text = brokerPort.ToString();

            SetUiMessage("Ready.");
            base.Start();

            CloseControlPanel();
        }

        protected override void DecodeMessage(string topic, byte[] message)
        {
            string msg = System.Text.Encoding.UTF8.GetString(message);
            Debug.Log("Received: " + msg);
            StoreMessage(msg);
            if (CompareTopic(topic, robotTopic))
            {
                try
                {
                    String[] topicArray = topic.Split('/');
                    // topicArray = swarm/robots/id/commands
                    ReceiveRobotMessage(int.Parse(topicArray[2]), msg);
                } 
                catch (Exception e)
                {
                    Debug.LogError("Error decoding message " + msg + " on topic " + topic + ": " + e);
                }
            }
        }

        private void StoreMessage(string eventMsg)
        {
            eventMessages.Add(eventMsg);
        }

        private void ProcessMessage(string msg)
        {
            AddUiMessage("Received: " + msg);
        }

        protected override void Update()
        {
            base.Update(); // call ProcessMqttEvents()

            if (eventMessages.Count > 0)
            {
                // Non-blocking alternative to the example code (check if it works)
                ProcessMessage(eventMessages[0]);
                eventMessages.RemoveAt(0);


                /*foreach (string msg in eventMessages)
                {
                    ProcessMessage(msg);
                }
                eventMessages.Clear();*/
            }
        }

        private void OnDestroy()
        {
            Disconnect();
        }

        private void OnValidate()
        {
            
        }

        public void OpenControlPanel()
        {
            controlPanelOpened = true;
            UpdateControlPanelUi();
        }

        public void CloseControlPanel()
        {
            controlPanelOpened = false;
            UpdateControlPanelUi();
        }

        private void UpdateControlPanelUi()
        {
            controlPanel.SetActive(controlPanelOpened);
            openControlPanelButton.SetActive(!controlPanelOpened);
            closeControlPanelButton.SetActive(controlPanelOpened);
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

        private void ReceiveRobotMessage(int id, String message)
        {
            Debug.Log("Received message " + message + " for ID " + id);
            robotHandler.MessageRobot(id, message);
        }
    }
}
