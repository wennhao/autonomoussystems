using System;
using UnityEngine;
using UnityEngine.InputSystem;

public class CameraMovement : MonoBehaviour
{
    [SerializeField]
    private Camera cam;

    [SerializeField]
    private float camStartDistance = 100;
    [SerializeField]
    private float camMinDistance = 10;
    [SerializeField]
    private float camMaxDistance = 1000;
    private float camDistance;

    [SerializeField] 
    private float mouseSensitivity = 0.3f;
    private float yaw;
    private float pitch;

    private bool ignoreMouse = true;

    // Start is called once before the first execution of Update after the MonoBehaviour is created
    void Start()
    {
        pitch = transform.localEulerAngles.x;
        yaw = transform.localEulerAngles.z;
        cam.transform.localPosition = new Vector3(0, camStartDistance, 0);
        camDistance = camStartDistance;

        UnlockCursor();
    }

    // Update is called once per frame
    void Update()
    {
        // Escape to unlock cursor
        if (Keyboard.current.escapeKey.wasPressedThisFrame)
        {
            UnlockCursor();
        }

        // Click to lock cursor
        if (Mouse.current.leftButton.wasPressedThisFrame && !UIControl.overUI)
        {
            LockCursor();
        }

        // Don't rotate when not locked
        if (Cursor.lockState == CursorLockMode.Locked && !ignoreMouse)
        {
            Vector2 mouseDelta = Mouse.current.delta.ReadValue();
            float mouseX = mouseDelta.x * mouseSensitivity;
            float mouseY = mouseDelta.y * mouseSensitivity;

            yaw += mouseX;
            pitch -= mouseY;

            pitch = Mathf.Clamp(pitch, -90f, 90f);

            transform.rotation = Quaternion.Euler(pitch, yaw, 0f);

            float scroll = Mouse.current.scroll.ReadValue().y;
            if (scroll != 0)
            {
                camDistance -= scroll;
                camDistance = Math.Clamp(camDistance, camMinDistance, camMaxDistance);
                cam.transform.localPosition = new Vector3(0, camDistance, 0);
            }
        }

        ignoreMouse = false;
    }

    private void LockCursor()
    {
        Cursor.lockState = CursorLockMode.Locked;
        Cursor.visible = false;
        ignoreMouse = true;
    }

    private void UnlockCursor()
    {
        Cursor.lockState = CursorLockMode.None;
        Cursor.visible = true;
    }
}
