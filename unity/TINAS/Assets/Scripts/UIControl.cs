using Unity.VisualScripting;
using UnityEngine;

public class UIControl : MonoBehaviour
{
    public static bool overUI = false;
    public static bool cameraLog = true;

    public static void HoverUI(bool _overUI)
    {
        overUI = _overUI;
    }

    public static void ToggleCameraLog()
    {
        cameraLog = !cameraLog;
    }
}
